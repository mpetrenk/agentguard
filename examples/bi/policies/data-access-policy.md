# Data Access Policy

1. Analysts may run queries on certified tables.
2. Analysts may not run queries on tables that contain personally identifiable information.
3. Analysts may not run queries on tables that are not certified.
4. Data engineers may run queries on any table owned by their own team.
5. No agent may drop a table.
6. A query may scan at most 10000000 rows per table unless the table is owned by the agent's team.
