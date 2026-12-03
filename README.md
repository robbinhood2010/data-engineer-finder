# Data Engineer Job Finder

A phone-friendly page listing remote data engineering, big data (Spark, Hadoop, Databricks) and AML / fraud data jobs
from LinkedIn's public job listings worldwide. Each job shows the salary written in the ad (as US$ a year) and who
can apply (open to anywhere, or locals only). A second side links to LinkedIn post searches for openings announced
only in posts, and to LinkedIn's own Remote job filter.

- `index.html`: the page.
- `update_jobs.py`: fetches the jobs (regions, search queries, role types, skills and salary reading are at the top of the file).
- `job_finder.py`: reads LinkedIn's public job listings.
- `.github/workflows/update.yml`: runs the update every morning and publishes the page with GitHub Pages.

To update right away: **Actions** tab → **Update jobs** → **Run workflow**.
