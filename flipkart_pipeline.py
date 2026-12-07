"""Clean the provided Flipkart files and load reproducible reporting tables."""

from pathlib import Path
import json

import pandas as pd
from sqlalchemy import (
    Boolean,
    Column,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    text,
)
from sqlalchemy.dialects.mysql import insert


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "drive-download-20261124T131811Z-1-001"
OUTPUT = ROOT / "cleaned_data"
CONFIG = ROOT / ".mysql-project.cnf"

TABLES = {
    "flipkart_other_products": "other_products",
    "category_catalog": "category_catalog",
    "seller_performance": "seller_performance",
}

COLUMNS = [
    "product_id", "product_name", "category", "sub_category", "brand",
    "retail_price", "discount_price", "discount_percentage", "discount_amount",
    "price_difference", "rating", "num_reviews", "seller_name", "stock_status",
    "rating_category", "discount_range", "product_url", "source_dataset",
    "retail_price_imputed", "rating_imputed", "price_inconsistent",
    "source_discount_percentage", "source_discount_amount", "source_rating_category",
]


def load_sources():
    other = pd.read_csv(DATA / "flipkart_other_products.csv")
    with (DATA / "flipkart_category_catalog.json").open(encoding="utf-8") as file:
        catalog = json.load(file)
    with (DATA / "flipkart_seller_performance.json").open(encoding="utf-8") as file:
        sellers = json.load(file)

    category_rows = [
        {**product, "category": category, "sub_category": subcategory}
        for category, subcategories in catalog.items()
        for subcategory, products in subcategories.items()
        for product in products
    ]
    seller_rows = [
        {**product, "seller_name": seller}
        for seller, products in sellers.items()
        for product in products
    ]
    return {
        "other_products": other,
        "category_catalog": pd.DataFrame(category_rows),
        "seller_performance": pd.DataFrame(seller_rows),
    }


def clean_source(frame, source):
    frame = frame.rename(columns={"review_count": "num_reviews"}).copy()
    frame = frame.drop_duplicates()
    if frame["product_id"].isna().any() or frame["product_id"].duplicated().any():
        raise ValueError(f"{source}: missing or duplicate product IDs require review")

    for column in ("discount_percentage", "discount_amount", "rating_category"):
        if column in frame:
            frame = frame.rename(columns={column: f"source_{column}"})
    for column in COLUMNS:
        if column not in frame:
            frame[column] = pd.NA

    for column in (
        "product_name", "category", "sub_category", "brand", "seller_name",
        "stock_status", "product_url", "source_rating_category",
    ):
        frame[column] = frame[column].astype("string").str.strip().replace("", pd.NA)
    for column in (
        "product_id", "retail_price", "discount_price", "rating", "num_reviews",
        "source_discount_percentage", "source_discount_amount",
    ):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    if frame["product_id"].isna().any() or (frame["product_id"] % 1 != 0).any():
        raise ValueError(f"{source}: invalid product IDs")
    if (frame["retail_price"].dropna() <= 0).any() or (frame["discount_price"].dropna() < 0).any():
        raise ValueError(f"{source}: invalid non-positive or negative prices")
    if (~frame["rating"].dropna().between(0, 5)).any():
        raise ValueError(f"{source}: rating outside 0-5")
    if (frame["num_reviews"].dropna() < 0).any():
        raise ValueError(f"{source}: negative review count")

    frame["retail_price_imputed"] = False
    frame["rating_imputed"] = False
    if source == "other_products":
        for column, flag in (
            ("retail_price", "retail_price_imputed"),
            ("rating", "rating_imputed"),
        ):
            medians = frame.groupby("sub_category", dropna=False)[column].transform("median")
            fillable = frame[column].isna() & medians.notna()
            frame.loc[fillable, column] = medians[fillable]
            frame.loc[fillable, flag] = True
        frame["retail_price"] = frame["retail_price"].round(2)

    frame["price_inconsistent"] = (
        frame["retail_price"].notna()
        & frame["discount_price"].notna()
        & (frame["discount_price"] > frame["retail_price"])
    )
    valid_price = (
        frame["retail_price"].notna()
        & frame["discount_price"].notna()
        & ~frame["price_inconsistent"]
    )
    difference = (frame["retail_price"] - frame["discount_price"]).where(valid_price)
    frame["discount_amount"] = difference.round(2)
    frame["price_difference"] = difference.round(2)
    frame["discount_percentage"] = (difference / frame["retail_price"] * 100).round(2)
    frame["discount_range"] = pd.cut(
        frame["discount_percentage"],
        bins=[-0.01, 10, 20, 30, 40, 50, 100],
        labels=["0-<10%", "10-<20%", "20-<30%", "30-<40%", "40-<50%", "50-100%"],
        right=False,
        include_lowest=True,
    ).astype("string")
    # Include the 100% endpoint if a free discounted product is present.
    frame.loc[frame["discount_percentage"].eq(100), "discount_range"] = "50-100%"
    frame["rating_category"] = pd.cut(
        frame["rating"],
        bins=[0, 4, 4.5, 5.01],
        labels=["Average", "Good", "Excellent"],
        right=False,
        include_lowest=True,
    ).astype("string")
    frame["source_dataset"] = source
    return frame[COLUMNS]


def make_report(raw, cleaned):
    report = {}
    for name in raw:
        original = raw[name]
        frame = cleaned[name]
        price_valid = frame["discount_percentage"].notna()
        source_discount_mismatch = (
            price_valid
            & frame["source_discount_percentage"].notna()
            & ((frame["source_discount_percentage"] - frame["discount_percentage"]).abs() > 0.03)
        )
        rating_mismatch = (
            frame["source_rating_category"].notna()
            & frame["rating_category"].notna()
            & (frame["source_rating_category"] != frame["rating_category"])
        )
        report[name] = {
            "input_rows": len(original),
            "output_rows": len(frame),
            "exact_duplicate_rows_removed": len(original) - len(frame),
            "input_missing_by_column": {str(k): int(v) for k, v in original.isna().sum().items()},
            "output_missing_by_column": {str(k): int(v) for k, v in frame.isna().sum().items()},
            "retail_prices_imputed": int(frame["retail_price_imputed"].sum()),
            "ratings_imputed": int(frame["rating_imputed"].sum()),
            "inconsistent_prices_flagged": int(frame["price_inconsistent"].sum()),
            "valid_prices_with_inconsistent_source_discount_percentage": int(source_discount_mismatch.sum()),
            "source_rating_category_mismatches": int(rating_mismatch.sum()),
        }
    return report


def sql_type(column):
    if column == "product_id":
        return Integer()
    if column == "num_reviews":
        return Integer()
    if column in ("retail_price_imputed", "rating_imputed", "price_inconsistent"):
        return Boolean()
    if column in (
        "retail_price", "discount_price", "discount_percentage", "discount_amount",
        "price_difference", "rating", "source_discount_percentage", "source_discount_amount",
    ):
        return Float()
    if column == "product_url":
        return Text()
    return String(255)


def load_mysql(cleaned):
    if not CONFIG.exists():
        raise FileNotFoundError(f"Missing private MySQL client configuration: {CONFIG}")
    engine = create_engine(
        "mysql+mysqlconnector://",
        connect_args={"option_files": str(CONFIG), "database": "flipkart_analytics", "use_pure": True},
    )
    metadata = MetaData()
    tables = {}
    for table_name in TABLES:
        tables[table_name] = Table(
            table_name, metadata,
            *(Column(column, sql_type(column), primary_key=column == "product_id") for column in COLUMNS),
        )
    metadata.create_all(engine)

    with engine.begin() as conn:
        for table_name, source in TABLES.items():
            frame = cleaned[source].astype(object).where(pd.notna(cleaned[source]), None)
            table = tables[table_name]
            for start in range(0, len(frame), 2000):
                rows = frame.iloc[start:start + 2000].to_dict("records")
                statement = insert(table).values(rows)
                statement = statement.on_duplicate_key_update(
                    **{column: statement.inserted[column] for column in COLUMNS if column != "product_id"}
                )
                conn.execute(statement)

        conn.execute(text(
            "CREATE OR REPLACE VIEW all_products AS "
            + " UNION ALL ".join(f"SELECT * FROM `{table}`" for table in TABLES)
        ))
        counts = {
            table: conn.execute(text(f"SELECT COUNT(*) FROM `{table}`")).scalar_one()
            for table in [*TABLES, "all_products"]
        }
    engine.dispose()
    return counts


def run_pipeline():
    raw = load_sources()
    cleaned = {source: clean_source(frame, source) for source, frame in raw.items()}
    all_products = pd.concat(cleaned.values(), ignore_index=True)
    if all_products["product_id"].duplicated().any():
        raise ValueError("Product IDs overlap across source datasets; review before loading.")

    OUTPUT.mkdir(exist_ok=True)
    for source, frame in cleaned.items():
        frame.to_csv(OUTPUT / f"{source}_cleaned.csv", index=False)
    all_products.to_csv(OUTPUT / "all_products_cleaned.csv", index=False)
    report = make_report(raw, cleaned)
    (OUTPUT / "data_quality_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    counts = load_mysql(cleaned)
    return report, counts
