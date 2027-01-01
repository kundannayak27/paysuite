"""Management reporting (finance and operations packs).

These sit beside the five statutory report modes in ``paysuite.reports``; nothing here is a
payroll deliverable and nothing here feeds BACS. Everything works from lists of
``EmployeePay`` objects as left by the pipeline.

Module map (kept up to date by hand, so check the code if in doubt):

    fmt             number and text formatting shared by the packs
    framework       column / page / totals rendering used by the class based reports
    selectors       walking EmployeePay lists: lines by month, site, grade, week
    budgets         budget tables and the table loader (finance sends these as text)
    mgmt_pack       monthly management pack
    overtime_analysis   overtime by site and grade
    variance        labour cost against budget
    agency_usage    agency usage and conversion analysis
    compliance      night work and working time summaries
    headcount       headcount and turnover
    kpi_text        KPI text dashboards
    bi_csv, bi_xml  exports for the finance BI loader
    legacy_reports  the pre-framework function reports (2016-2019), still run by two sites
    runner          name -> report lookup used by the helpdesk and the month end checklist
"""

REPORTING_VERSION = "2.7"
