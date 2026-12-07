"""Local Streamlit dashboard for the cleaned Flipkart MySQL dataset."""

from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError


ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / ".mysql-project.cnf"

SQL_QUESTIONS = {
    "1. Listings and average rating": """
        SELECT COUNT(*) AS listings, AVG(rating) AS average_rating
        FROM all_products
    """,
    "2. Retail price summary": """
        SELECT COUNT(retail_price) AS priced_listings, MIN(retail_price) AS min_price,
               MAX(retail_price) AS max_price, AVG(retail_price) AS average_price
        FROM all_products
    """,
    "3. Calculated discount summary": """
        SELECT COUNT(discount_percentage) AS valid_discounts,
               MIN(discount_percentage) AS min_discount,
               MAX(discount_percentage) AS max_discount,
               AVG(discount_percentage) AS average_discount
        FROM all_products
    """,
    "4. Products with discount over 30%": """
        SELECT product_id, product_name, category, discount_percentage
        FROM all_products WHERE discount_percentage > 30
        ORDER BY discount_percentage DESC, product_id LIMIT 100
    """,
    "5. Products rated at least 4": """
        SELECT product_id, product_name, rating, num_reviews
        FROM all_products WHERE rating >= 4
        ORDER BY rating DESC, num_reviews DESC, product_id LIMIT 100
    """,
    "6. Listings by category and subcategory": """
        SELECT category, sub_category, COUNT(*) AS listings
        FROM all_products WHERE category IS NOT NULL AND sub_category IS NOT NULL
        GROUP BY category, sub_category ORDER BY listings DESC
    """,
    "7. Average discount by category": """
        SELECT category, COUNT(discount_percentage) AS valid_discounts,
               AVG(discount_percentage) AS average_discount
        FROM all_products WHERE category IS NOT NULL
        GROUP BY category ORDER BY average_discount DESC
    """,
    "8. Categories with over 100 listings": """
        SELECT category, COUNT(*) AS listings FROM all_products
        WHERE category IS NOT NULL GROUP BY category HAVING COUNT(*) > 100
        ORDER BY listings DESC
    """,
    "9. Brands with over 10 listings": """
        SELECT brand, COUNT(*) AS listings FROM all_products
        WHERE brand IS NOT NULL GROUP BY brand HAVING COUNT(*) > 10
        ORDER BY listings DESC
    """,
    "10. Top 10 calculated discounts": """
        SELECT product_id, product_name, discount_percentage, discount_amount
        FROM all_products WHERE discount_percentage IS NOT NULL
        ORDER BY discount_percentage DESC, product_id LIMIT 10
    """,
    "11. Seller ratings and review counts": """
        SELECT seller_name, COUNT(*) AS listings, AVG(rating) AS average_rating,
               SUM(num_reviews) AS total_reviews
        FROM all_products WHERE seller_name IS NOT NULL
        GROUP BY seller_name ORDER BY listings DESC
    """,
    "12. Sellers with over 10,000 reviews": """
        SELECT seller_name, SUM(num_reviews) AS total_reviews
        FROM all_products WHERE seller_name IS NOT NULL
        GROUP BY seller_name HAVING SUM(num_reviews) > 10000
        ORDER BY total_reviews DESC
    """,
    "13. Products above the average selling price": """
        SELECT product_id, product_name, discount_price
        FROM all_products
        WHERE discount_price > (SELECT AVG(discount_price) FROM all_products)
        ORDER BY discount_price DESC, product_id LIMIT 100
    """,
    "14. Combined sources using UNION ALL": """
        SELECT 'other_products' AS source_dataset, product_id, product_name, seller_name
        FROM flipkart_other_products
        UNION ALL
        SELECT 'category_catalog', product_id, product_name, NULL
        FROM category_catalog
        UNION ALL
        SELECT 'seller_performance', product_id, product_name, seller_name
        FROM seller_performance
        LIMIT 100
    """,
    "15. Products joined to seller summaries": """
        SELECT p.product_id, p.product_name, p.rating, p.num_reviews, p.stock_status,
               p.seller_name, s.average_seller_rating, s.total_seller_reviews
        FROM all_products AS p
        JOIN (
            SELECT seller_name, AVG(rating) AS average_seller_rating,
                   SUM(num_reviews) AS total_seller_reviews
            FROM all_products WHERE seller_name IS NOT NULL GROUP BY seller_name
        ) AS s ON p.seller_name = s.seller_name
        ORDER BY p.product_id LIMIT 100
    """,
}


@st.cache_resource
def get_engine():
    if not CONFIG.is_file():
        raise FileNotFoundError("The private MySQL project configuration file is missing.")
    return create_engine(
        "mysql+mysqlconnector://",
        connect_args={"option_files": str(CONFIG), "database": "flipkart_analytics", "use_pure": True},
        pool_pre_ping=True,
    )


@st.cache_data(ttl=30, show_spinner="Loading products from MySQL...")
def load_products():
    with get_engine().connect() as connection:
        return pd.read_sql_query(text("SELECT * FROM all_products"), connection)


def display_number(value, suffix="", decimals=1):
    return "Not available" if pd.isna(value) else f"{value:,.{decimals}f}{suffix}"


def count_chart(frame, column, label, title):
    counts = (
        frame.dropna(subset=[column])
        .groupby(column, observed=True)
        .size()
        .reset_index(name="Listings")
        .sort_values("Listings", ascending=False)
    )
    if counts.empty:
        st.info(f"No {label.lower()} data is available for this selection.")
        return
    counts = counts.rename(columns={column: label})
    st.plotly_chart(px.bar(counts, x=label, y="Listings", title=title), width="stretch")


def filters(products):
    st.sidebar.header("Filters")
    selected = products
    for column, label in [
        ("source_dataset", "Source"),
        ("category", "Category"),
        ("sub_category", "Subcategory"),
        ("brand", "Brand"),
        ("seller_name", "Seller"),
        ("stock_status", "Stock status"),
    ]:
        options = sorted(selected[column].dropna().astype(str).unique().tolist())
        choice = st.sidebar.selectbox(label, ["All"] + options, key=f"filter_{column}")
        if choice != "All":
            selected = selected[selected[column].eq(choice)]

    if st.sidebar.checkbox("Filter rating"):
        low, high = st.sidebar.slider("Rating", 0.0, 5.0, (0.0, 5.0), 0.1)
        selected = selected[selected["rating"].between(low, high)]
    if st.sidebar.checkbox("Filter selling price"):
        low = st.sidebar.number_input("Minimum selling price", min_value=0.0, value=0.0)
        high = st.sidebar.number_input(
            "Maximum selling price", min_value=0.0, value=150000.0
        )
        selected = selected[selected["discount_price"].between(low, high)]
    if st.sidebar.checkbox("Filter calculated discount"):
        low, high = st.sidebar.slider("Discount (%)", 0, 100, (0, 100))
        selected = selected[selected["discount_percentage"].between(low, high)]
    if st.sidebar.checkbox("Exclude inconsistent prices"):
        selected = selected[selected["price_inconsistent"].fillna(0).eq(0)]
    if st.sidebar.checkbox("Exclude imputed retail prices"):
        selected = selected[selected["retail_price_imputed"].fillna(0).eq(0)]
    st.sidebar.caption(
        "Selecting a value or range excludes listings where that field is missing. "
        "SQL Explorer and Product Management use the full database."
    )
    return selected


def dashboard(df):
    st.header("Dashboard")
    cols = st.columns(4)
    cols[0].metric("Listings", f"{len(df):,}")
    cols[1].metric("Average rating", display_number(df["rating"].mean(), decimals=2))
    cols[2].metric("Average calculated discount", display_number(df["discount_percentage"].mean(), "%"))
    cols[3].metric("Average retail price", display_number(df["retail_price"].mean(), decimals=2))
    st.caption(
        "Averages exclude missing values; invalid price pairs have no calculated discount. "
        "Average retail price includes flagged and imputed values unless filtered out. "
        "Review counts are not sales."
    )
    left, right = st.columns(2)
    with left:
        count_chart(df, "category", "Category", "Listings by category")
    with right:
        count_chart(df, "stock_status", "Stock status", "Listings by stock status")
    st.info(
        f"{int(df['category'].isna().sum()):,} selected listings have no category; "
        f"{int(df['price_inconsistent'].fillna(0).sum()):,} have inconsistent prices."
    )


def explorer(df):
    st.header("Data Explorer")
    st.write(f"{len(df):,} matching listings")
    search = st.text_input("Search product name or ID").strip()
    if search:
        df = df[
            df["product_name"].fillna("").str.contains(search, case=False, regex=False)
            | df["product_id"].astype(str).str.contains(search, regex=False)
        ]
    st.caption(f"Showing the first 1,000 of {len(df):,} matches. Download includes all matches.")
    st.dataframe(df.head(1000), width="stretch", hide_index=True)
    st.download_button(
        "Download matching listings as CSV",
        df.to_csv(index=False).encode("utf-8"),
        "flipkart_filtered_products.csv",
        "text/csv",
    )


def product_analysis(df):
    st.header("Product and Customer Analysis")
    st.caption("Review counts indicate the number of reviews, not units sold.")
    left, right = st.columns(2)
    with left:
        count_chart(df, "rating_category", "Rating category", "Listings by rating category")
    with right:
        count_chart(df, "source_dataset", "Source", "Listings by source")
    st.subheader("Most reviewed listings")
    st.dataframe(
        df.sort_values("num_reviews", ascending=False, na_position="last")[
            ["product_id", "product_name", "category", "rating", "num_reviews", "source_dataset"]
        ].head(20),
        width="stretch", hide_index=True,
    )
    sample = df.dropna(subset=["rating", "num_reviews"])
    if not sample.empty:
        sample = sample.sample(min(len(sample), 3000), random_state=42)
        st.plotly_chart(
            px.scatter(sample, x="rating", y="num_reviews", color="source_dataset",
                       title="Rating versus review count (sample of up to 3,000 listings)"),
            width="stretch",
        )


def category_analysis(df):
    st.header("Category and Brand Analysis")
    st.caption("Listings with missing category or brand are excluded from the respective chart.")
    left, right = st.columns(2)
    with left:
        count_chart(df, "sub_category", "Subcategory", "Listings by subcategory")
    with right:
        count_chart(df, "brand", "Brand", "Listings by brand")
    summary = (
        df.dropna(subset=["category"])
        .groupby("category", observed=True)
        .agg(listings=("product_id", "size"), average_rating=("rating", "mean"),
             average_retail_price=("retail_price", "mean"),
             average_selling_price=("discount_price", "mean"),
             average_discount=("discount_percentage", "mean"))
        .reset_index()
    )
    st.subheader("Category summary")
    st.dataframe(summary, width="stretch", hide_index=True)
    if not summary.empty:
        prices = summary.melt(
            id_vars="category",
            value_vars=["average_retail_price", "average_selling_price"],
            var_name="Price", value_name="Average",
        )
        st.plotly_chart(
            px.bar(prices, x="category", y="Average", color="Price", barmode="group",
                   title="Average retail and selling prices by category"),
            width="stretch",
        )


def pricing_analysis(df):
    st.header("Pricing and Discount Analysis")
    st.caption(
        "Discounts are calculated only for valid price pairs. Imputed retail prices are "
        "included unless excluded in the sidebar."
    )
    left, right = st.columns(2)
    with left:
        count_chart(df, "discount_range", "Discount range", "Listings by calculated discount")
    with right:
        summary = (
            df.dropna(subset=["category", "discount_percentage"])
            .groupby("category", observed=True)["discount_percentage"]
            .mean().reset_index()
        )
        if summary.empty:
            st.info("No valid category discounts in this selection.")
        else:
            st.plotly_chart(
                px.bar(summary, x="category", y="discount_percentage",
                       title="Average calculated discount by category"),
                width="stretch",
            )
    st.subheader("Highest calculated discount amounts")
    st.dataframe(
        df.dropna(subset=["discount_amount"]).sort_values("discount_amount", ascending=False)[
            ["product_id", "product_name", "retail_price", "discount_price",
             "discount_amount", "discount_percentage", "retail_price_imputed"]
        ].head(20),
        width="stretch", hide_index=True,
    )


def seller_analysis(df):
    st.header("Seller Analysis")
    st.caption("Listings with no seller are excluded. Review totals are not sales totals.")
    known = df.dropna(subset=["seller_name"])
    if known.empty:
        st.info("No seller data is available for this selection.")
        return
    summary = (
        known.groupby("seller_name", observed=True)
        .agg(listings=("product_id", "size"), average_rating=("rating", "mean"),
             total_reviews=("num_reviews", "sum"),
             average_discount=("discount_percentage", "mean"))
        .reset_index().sort_values("listings", ascending=False)
    )
    st.dataframe(summary, width="stretch", hide_index=True)
    st.plotly_chart(
        px.bar(summary, x="seller_name", y="listings", title="Listings by seller"),
        width="stretch",
    )
    stocks = (
        known.dropna(subset=["stock_status"])
        .groupby(["seller_name", "stock_status"], observed=True)
        .size().reset_index(name="listings")
    )
    if not stocks.empty:
        st.plotly_chart(
            px.bar(stocks, x="seller_name", y="listings", color="stock_status",
                   title="Stock status by seller"),
            width="stretch",
        )


def data_quality(df):
    st.header("Data Quality")
    st.caption(
        "These counts reflect the current filtered database, not the original import report."
    )
    metrics = st.columns(4)
    metrics[0].metric("Inconsistent prices", f"{int(df['price_inconsistent'].fillna(0).sum()):,}")
    metrics[1].metric("Imputed retail prices", f"{int(df['retail_price_imputed'].fillna(0).sum()):,}")
    metrics[2].metric("Imputed ratings", f"{int(df['rating_imputed'].fillna(0).sum()):,}")
    rating_mismatch = (
        df["source_rating_category"].notna()
        & df["rating_category"].notna()
        & df["source_rating_category"].ne(df["rating_category"])
    )
    metrics[3].metric("Source rating label mismatches", f"{int(rating_mismatch.sum()):,}")
    discount_mismatch = (
        df["source_discount_percentage"].notna()
        & df["discount_percentage"].notna()
        & (df["source_discount_percentage"] - df["discount_percentage"]).abs().gt(0.03)
    )
    st.write(
        f"Source discount differs from the calculated value for "
        f"{int(discount_mismatch.sum()):,} listings with valid price pairs."
    )
    missing = df.isna().sum().rename("missing").to_frame()
    missing["percent"] = (missing["missing"] * 100 / len(df)).round(2) if len(df) else 0
    st.subheader("Missing values")
    st.dataframe(missing, width="stretch")
    flagged = df[df["price_inconsistent"].fillna(0).eq(1)]
    st.subheader("Examples of inconsistent prices")
    st.dataframe(
        flagged[["product_id", "product_name", "source_dataset", "retail_price",
                 "discount_price", "retail_price_imputed"]].head(100),
        width="stretch", hide_index=True,
    )
    st.caption(
        "Source discount and rating labels are preserved in the data. Missing fields are "
        "not zero, and this dashboard cannot determine the correct value for invalid source prices."
    )


def sql_explorer():
    st.header("SQL Query Explorer")
    st.caption("Predefined queries run against the full database, independently of sidebar filters.")
    name = st.selectbox("Business question", list(SQL_QUESTIONS))
    query = SQL_QUESTIONS[name].strip()
    st.code(query, language="sql")
    with get_engine().connect() as connection:
        result = pd.read_sql_query(text(query), connection)
    st.dataframe(result, width="stretch", hide_index=True)
    st.download_button(
        "Download query results as CSV", result.to_csv(index=False).encode("utf-8"),
        "flipkart_sql_results.csv", "text/csv",
    )


def product_values(name, category, subcategory, brand, retail, selling, rating, reviews, seller, stock):
    if not all(value.strip() for value in (name, category, subcategory, brand, seller)):
        raise ValueError("Product name, category, subcategory, brand, and seller are required.")
    if retail <= 0 or selling < 0 or selling > retail:
        raise ValueError("Retail price must be positive and selling price must be between zero and retail price.")
    if not 0 <= rating <= 5 or reviews < 0:
        raise ValueError("Rating must be 0–5 and review count cannot be negative.")
    amount = round(retail - selling, 2)
    percentage = round((retail - selling) / retail * 100, 2)
    if percentage < 10:
        discount_range = "0-<10%"
    elif percentage < 20:
        discount_range = "10-<20%"
    elif percentage < 30:
        discount_range = "20-<30%"
    elif percentage < 40:
        discount_range = "30-<40%"
    elif percentage < 50:
        discount_range = "40-<50%"
    else:
        discount_range = "50-100%"
    rating_category = "Average" if rating < 4 else "Good" if rating < 4.5 else "Excellent"
    return {
        "product_name": name.strip(), "category": category.strip(),
        "sub_category": subcategory.strip(), "brand": brand.strip(),
        "retail_price": retail, "discount_price": selling, "rating": rating,
        "num_reviews": reviews, "seller_name": seller.strip(), "stock_status": stock,
        "discount_amount": amount, "price_difference": amount,
        "discount_percentage": percentage, "discount_range": discount_range,
        "rating_category": rating_category, "retail_price_imputed": False,
        "rating_imputed": False, "price_inconsistent": False,
    }


def save_product(connection, product_id, values, creating):
    if creating:
        exists = connection.execute(
            text("SELECT COUNT(*) FROM all_products WHERE product_id = :id"), {"id": product_id}
        ).scalar_one()
        if exists:
            raise ValueError("That product ID already exists in the database.")
        values = {**values, "product_id": product_id, "source_dataset": "other_products"}
        columns = ", ".join(f"`{column}`" for column in values)
        placeholders = ", ".join(f":{column}" for column in values)
        connection.execute(
            text(f"INSERT INTO flipkart_other_products ({columns}) VALUES ({placeholders})"), values
        )
    else:
        assignments = ", ".join(f"`{column}` = :{column}" for column in values)
        result = connection.execute(
            text(f"UPDATE flipkart_other_products SET {assignments} WHERE product_id = :product_id"),
            {**values, "product_id": product_id},
        )
        if result.rowcount != 1:
            raise ValueError("Product no longer exists; reload and try again.")


def product_management():
    st.header("Product Management")
    st.warning(
        "Changes affect only flipkart_other_products in MySQL. Rerunning the cleaning "
        "notebook restores original source rows and can overwrite edits or restore deletions. "
        "Existing CSV exports are not updated automatically."
    )
    action = st.radio("Action", ["Create", "Read", "Update", "Delete"], horizontal=True)
    product_id = int(st.number_input("Product ID", min_value=1, max_value=2147483647, value=1, step=1))
    with get_engine().connect() as connection:
        row = connection.execute(
            text("SELECT * FROM flipkart_other_products WHERE product_id = :id"), {"id": product_id}
        ).mappings().first()

    if action == "Read":
        if row:
            st.dataframe(pd.DataFrame([dict(row)]), width="stretch", hide_index=True)
        else:
            st.info("No product with this ID exists in flipkart_other_products.")
        return
    if action == "Delete":
        if not row:
            st.info("No product with this ID exists in flipkart_other_products.")
            return
        st.write(f"Delete **{row['product_name']}** (ID {product_id})?")
        with st.form("delete_product"):
            confirmed = st.checkbox("I understand this deletes the MySQL row.")
            submit = st.form_submit_button("Delete product", type="primary")
        if submit:
            if not confirmed:
                st.error("Confirm the deletion first.")
                return
            with get_engine().begin() as connection:
                result = connection.execute(
                    text("DELETE FROM flipkart_other_products WHERE product_id = :id"),
                    {"id": product_id},
                )
                if result.rowcount != 1:
                    raise ValueError("Product no longer exists; reload and try again.")
            load_products.clear()
            st.success("Product deleted from MySQL.")
        return

    if action == "Update" and not row:
        st.info("No product with this ID exists in flipkart_other_products.")
        return
    defaults = dict(row) if action == "Update" else {}
    with st.form(f"product_{action}_{product_id}"):
        name = st.text_input("Product name", value=defaults.get("product_name") or "", max_chars=255)
        category = st.text_input("Category", value=defaults.get("category") or "", max_chars=255)
        subcategory = st.text_input("Subcategory", value=defaults.get("sub_category") or "", max_chars=255)
        brand = st.text_input("Brand", value=defaults.get("brand") or "", max_chars=255)
        retail = st.number_input("Retail price", min_value=0.0, value=float(defaults.get("retail_price") or 0), step=1.0)
        selling = st.number_input("Selling price", min_value=0.0, value=float(defaults.get("discount_price") or 0), step=1.0)
        rating = st.number_input("Rating", min_value=0.0, max_value=5.0, value=float(defaults.get("rating") or 0), step=0.1)
        reviews = st.number_input("Number of reviews", min_value=0, max_value=2147483647, value=int(defaults.get("num_reviews") or 0), step=1)
        seller = st.text_input("Seller", value=defaults.get("seller_name") or "", max_chars=255)
        choices = ["In Stock", "Limited Stock", "Out of Stock"]
        current_stock = defaults.get("stock_status")
        stock = st.selectbox("Stock status", choices, index=choices.index(current_stock) if current_stock in choices else 0)
        submitted = st.form_submit_button(f"{action} product", type="primary")
    if submitted:
        try:
            values = product_values(name, category, subcategory, brand, retail, selling, rating, reviews, seller, stock)
            with get_engine().begin() as connection:
                save_product(connection, product_id, values, action == "Create")
            load_products.clear()
            st.success(f"Product {'created' if action == 'Create' else 'updated'} in MySQL.")
        except ValueError as exc:
            st.error(str(exc))


def main():
    st.set_page_config(page_title="Flipkart Analytics", page_icon="📊", layout="wide")
    st.title("Flipkart Product Analytics")
    page = st.sidebar.radio(
        "Page",
        ["Dashboard", "Data Explorer", "Product Analysis", "Category & Brand",
         "Pricing & Discount", "Seller Analysis", "Data Quality", "SQL Query Explorer",
         "Product Management"],
    )
    try:
        if page == "SQL Query Explorer":
            sql_explorer()
        elif page == "Product Management":
            product_management()
        else:
            df = filters(load_products())
            pages = {
                "Dashboard": dashboard,
                "Data Explorer": explorer,
                "Product Analysis": product_analysis,
                "Category & Brand": category_analysis,
                "Pricing & Discount": pricing_analysis,
                "Seller Analysis": seller_analysis,
                "Data Quality": data_quality,
            }
            pages[page](df)
    except (SQLAlchemyError, FileNotFoundError):
        st.error(
            "Could not access MySQL. Check that mysql@8.4 is running and "
            "the private .mysql-project.cnf file exists."
        )


if __name__ == "__main__":
    main()
