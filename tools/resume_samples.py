"""Nine made-up candidates, one for each of Buddy's jobs, with resumes written the way real ones are: several jobs, mixed detail,
some lines that say little. Used by tools/realism_check.py together with the job descriptions in job_samples.py."""

PEOPLE = {
    "software_developer": ("mid", """Karim Haddad
Software Engineer
EXPERIENCE
Software Engineer, Tidewater Bookings, Mar 2022 - Present
- Split the booking confirmation step out of a Django monolith into its own service, using RabbitMQ
- Added Redis caching to the availability search and brought the slowest requests from 1.8 s down to 400 ms
- Take part in the on-call rotation, wrote runbooks for the three most common alerts
Junior Developer, Pixel & Oak (web agency), 2020 - 2022
- Built shop integrations for eight clients with PHP and JavaScript
- Moved deployments from manual FTP uploads to GitHub Actions
SKILLS
Python, Django, PostgreSQL, Redis, RabbitMQ, Docker, JavaScript"""),
    "data_scientist": ("junior", """Ines Carvalho
MSc Statistics, 2025
PROJECTS AND INTERNSHIP
Data Science Intern, GreenBasket Groceries, summer 2024
- Forecast weekly demand for 40 fresh products with gradient boosting, compared it with last year's sales as a baseline
- Found that missing stock days made sales look like low demand and corrected for it
Master's thesis
- Estimated the effect of a city bike subsidy on commuting with difference in differences
University project
- Classified customer emails with logistic regression and TF-IDF
SKILLS
Python, pandas, scikit-learn, R, SQL (basic)"""),
    "business_analyst": ("senior", """Dorota Zielinska
Senior Business Analyst
WORK HISTORY
Senior Business Analyst, Meridian Insurance, 2018 - Present
- Led requirements for the replacement of a 15-year-old claims system across four departments
- Mapped the claims process and removed two approval steps, average handling time went from 11 to 7 days
- Mentor two junior analysts
Business Analyst, Norvik Logistics, 2013 - 2018
- Built Excel and SQL reports for warehouse managers
- Ran workshops with drivers and planners to agree on a new delivery slot process
SKILLS
Requirements, process mapping (BPMN), SQL, Excel, Power BI, stakeholder workshops"""),
    "product_analyst": ("mid", """Tomás Rivera
Product Analyst
EXPERIENCE
Product Analyst, Lumo Fitness App, 2022 - Present
- Defined the activation metric (three workouts in the first ten days) that the growth team now uses
- Analysed a paywall experiment: sign-ups fell, revenue per visitor rose, recommended keeping it for new users only
- Built the weekly retention dashboard in Looker
Marketing Analyst, Casa Verde, 2020 - 2022
- Reported campaign results from Google Ads and email in Excel
SKILLS
SQL, Looker, Python (pandas), experiment analysis, Amplitude"""),
    "product_manager": ("senior", """Grace Mbeki
Product Manager
EXPERIENCE
Lead Product Manager, Payments, Orbita Marketplace, 2020 - Present
- Introduced instalment payments in three countries together with legal, risk and two outside providers
- Stopped a loyalty wallet project after six months because sellers did not use it
- Lead two product managers and own the payments roadmap
Product Manager, Fernway Travel, 2016 - 2020
- Rebuilt the refund flow, support tickets about refunds went down by a third
Support Team Lead, Fernway Travel, 2014 - 2016
SKILLS
Roadmaps, discovery interviews, payments regulation (PSD2), SQL for own analysis"""),
    "ai_engineer": ("mid", """Yuto Nakamura
Machine Learning Engineer
EXPERIENCE
ML Engineer, Clausewise (legal software), 2023 - Present
- Built document search over 200,000 contracts with embeddings and a reranker, lawyers see the source paragraph next to each answer
- Wrote an evaluation set of 300 questions with two lawyers, run on every prompt change
- Replaced a large hosted model with a smaller fine-tuned one for clause labelling to cut cost
Software Engineer, Hoshi Retail, 2020 - 2023
- Maintained the product recommendation service in Python and FastAPI
SKILLS
Python, FastAPI, PyTorch, LangGraph, pgvector, Docker, AWS"""),
    "data_engineer": ("senior", """Elif Demir
Data Engineer
EXPERIENCE
Senior Data Engineer, Voltgrid Energy, 2019 - Present
- Run the pipeline that loads readings from 1.2 million smart meters every 15 minutes (Kafka, Spark, Delta Lake)
- Moved nightly batch jobs from cron scripts to Airflow after a silent failure left finance with wrong invoices
- Set data contracts with three source teams
Data Warehouse Developer, Anadolu Retail, 2014 - 2019
- Modelled the sales warehouse in SQL Server, slowly changing dimensions for stores and products
SKILLS
Spark, Kafka, Airflow, Delta Lake, SQL, Python, Azure"""),
    "hr": ("mid", """Priyanka Nair
HR Business Partner
EXPERIENCE
HR Generalist, Bluepeak Software, 2021 - Present
- Partner for the engineering department, about 120 people
- Shortened the hiring process from five interviews to three and trained interviewers on structured questions
- Handled a team restructuring with 14 changed roles
Recruiter, TalentBridge, 2018 - 2021
- Filled sales and support positions for small companies
SKILLS
Employee relations, recruiting, onboarding, performance reviews, Workday"""),
    "career_change": ("junior", """Sam Whitlock
Looking for a first data role
EXPERIENCE
Restaurant Shift Manager, The Copper Pan, 2019 - 2025
- Planned shifts for 18 people and ordered stock every week
- Built a spreadsheet that predicts how much fish to order from bookings and weather, less was thrown away
- Trained new staff
EDUCATION AND COURSES
Google Data Analytics Certificate, 2025
- Final project: bike rental data, cleaned in SQL and shown in Tableau
SKILLS
Excel, SQL, Tableau, customer service"""),
}
# Who applies for which job: (person, job description or none).
APPLIES = (("software_developer", "software_developer"), ("data_scientist", ""), ("business_analyst", "business_analyst"), ("product_analyst", ""),
           ("product_manager", "product_manager"), ("ai_engineer", "ai_engineer"), ("data_engineer", ""), ("hr", ""), ("career_change", "business_analyst"))
