# Flipkart Product Analytics

## Put the project on GitHub

Create an **empty private** repository on your personal GitHub account. The raw
CSV/JSON files will be included: check that you have permission to store them
there. The generated `cleaned_data/`, local environments and private MySQL
credential files are ignored. GitHub does not contain your live MySQL database
or edits made through the app.

On the Mac, in this directory, initialize a new local repository if it is not
already a Git repository, then stage only the intended project files:

```bash
git init
git add .gitignore .streamlit app.py flipkart_pipeline.py setup_windows.py \
  requirements.txt README.md Flipkart_Data_Cleaning.ipynb \
  drive-download-20261124T131811Z-1-001
git status
```

Review the staged files, then create the first commit and push it to the private
repository you created:

```bash
git commit -m "Add Flipkart analytics project"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git
git push -u origin main
```

Replace the URL with your repository's URL. Git's commit name/email must be
configured. GitHub may ask you to authenticate using a browser or a personal
access token; GitHub CLI is optional. Do not enter a GitHub account password as
an HTTPS Git password.

## Set up the app on Windows

Windows needs Git, Python 3.12, and an installed and running MySQL server.
The setup script does not install these system tools or start MySQL services.
From PowerShell:

```powershell
git clone https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git
cd YOUR_REPOSITORY
py -3.12 setup_windows.py
```

The script creates or reuses `.venv`, installs `requirements.txt`, registers a
project Jupyter kernel, and starts the app on `http://localhost:8501`. On the
first run it asks for MySQL administrator credentials, creates a new local
project database and account, and saves a generated project password to
`.mysql-project.cnf` with Windows user-only/SYSTEM access. It never saves the
administrator password. Existing configuration, databases, and project users
are not overwritten; incomplete or unrelated schemas are left unchanged.

When the database is empty, the script asks before loading the original raw
files. This gives a fresh 100,000-row dataset, **not** any edits made to the
Mac database. To preserve those edits, export the Mac database separately,
decline the initial raw-data load, and restore the backup into the empty
Windows database before running the script again. The restore must include
the three tables and `all_products` view. Protect backups and do not commit them.
For example, on the Mac:

```bash
/opt/homebrew/opt/mysql@8.4/bin/mysqldump \
  --defaults-extra-file=.mysql-project.cnf \
  --single-transaction --no-tablespaces --set-gtid-purged=OFF \
  flipkart_analytics > flipkart_backup.sql
```

Copy that backup securely to Windows and, from the project directory, restore
it to the empty database using the new project account (MySQL's `bin` folder
must be on PATH):

```powershell
cmd /c 'mysql --defaults-extra-file=.mysql-project.cnf flipkart_analytics < flipkart_backup.sql'
py -3.12 setup_windows.py
```

Do not restore over a database containing data you need: the dump can drop and
replace tables. If using an already existing database, create a private
`.mysql-project.cnf` manually for an authorized local project account:

```ini
[client]
user=flipkart_project
password=YOUR_WINDOWS_PROJECT_PASSWORD
host=127.0.0.1
port=3306
```

Restrict the file's Windows permissions to your account, and never commit or
share it. The account must have appropriate privileges on the project database.

## Run the dashboard

The app uses the `flipkart_analytics` MySQL database and the private
`.mysql-project.cnf` file in this directory. On this Mac, start MySQL if necessary:

```bash
brew services start mysql@8.4
```

From this directory, launch the app using the existing Python environment:

```bash
/Users/kvasudevan/Projects/envs/tools_env/bin/python -m streamlit run app.py
```

Open the local address printed by Streamlit, normally http://localhost:8501.
The project configuration binds the server to `127.0.0.1`. The app has no
application-level login and includes database write/delete controls; do not
expose it to a network or share it with untrusted users.

The installed direct dependencies are recorded in `requirements.txt`. In another
Python 3.12 virtual environment, install them with `python -m pip install -r
requirements.txt`. A separate MySQL server, project database, and private
`.mysql-project.cnf` are also required. Never share or commit credential files.

## Dashboard

Use the sidebar to select a page and filter by source, category, subcategory,
brand, seller, stock status, rating, price, or calculated discount. Optional
quality filters exclude inconsistent prices or imputed retail prices. Filtering
on a field excludes rows where it is missing. SQL Query Explorer and Product
Management operate on the full database, not the sidebar selection.

The app includes product, category/brand, pricing, seller and data-quality
analysis; CSV downloads; and 15 predefined business SQL queries. The combined
`all_products` view uses `UNION ALL` because the three sources contain different
product IDs. Some sources lack seller, category, or price fields. Missing values
are not zeros, and review counts are not sales.

Calculated discounts are blank for inconsistent price pairs. Some retail prices
and ratings in the original CSV were filled with subcategory medians; the
corresponding flags remain available for filtering. Source discount values and
rating labels are retained for comparison with recalculated values.

## Product changes and data refresh

Product Management can read, create, update and delete rows in
`flipkart_other_products` only. New IDs must not already occur in any source.
Mutations are permanent MySQL changes; deleting a row requires confirmation.
Existing CSV exports are not automatically updated by the dashboard.

`Flipkart_Data_Cleaning.ipynb` runs `flipkart_pipeline.py` to regenerate the
exports in `cleaned_data/` and upsert the original source records. Rerunning it
**overwrites edits to original IDs and restores deleted original rows**; it does
not remove newly created rows. Back up or export any edits you need to keep
before rerunning the notebook.
