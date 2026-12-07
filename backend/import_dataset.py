"""
import_dataset.py
Imports the sample_data CSVs (data_access_logs.csv + user_profiles.csv),
maps columns to the SentinelGuard schema, derives missing fields,
runs every log event through the detection engine, and seeds the database.
Pure Python implementation (no pandas/numpy required for serverless compatibility).
"""
import os
import sys
import csv
import random
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))
import database
import detection_engine

SAMPLE_DATA_DIR = os.path.join(os.path.dirname(__file__), '..', 'sample_data')
LOGS_CSV = os.path.join(SAMPLE_DATA_DIR, 'data_access_logs.csv')
PROFILES_CSV = os.path.join(SAMPLE_DATA_DIR, 'user_profiles.csv')

ACTION_TO_QUERY_TYPE = {
    'export_data':      'EXPORT',
    'sql_query':        'SELECT',
    'api_call':         'API',
    'admin_operation':  'UPDATE',
    'login':            'SELECT',
    'file_access':      'SELECT',
}

SENSITIVITY_MAP = {
    'low':    'LOW',
    'medium': 'MEDIUM',
    'high':   'HIGH',
}

BASE_ROWCOUNTS = {
    ('EXPORT',  'LOW'):      5000,
    ('EXPORT',  'MEDIUM'):   9000,
    ('EXPORT',  'HIGH'):    18000,
    ('SELECT',  'LOW'):       300,
    ('SELECT',  'MEDIUM'):    800,
    ('SELECT',  'HIGH'):     2500,
    ('API',     'LOW'):       150,
    ('API',     'MEDIUM'):    500,
    ('API',     'HIGH'):     1200,
    ('UPDATE',  'LOW'):        50,
    ('UPDATE',  'MEDIUM'):    120,
    ('UPDATE',  'HIGH'):      300,
}

SYSTEMS_TO_ASSETS = {
    'AD':           'active_directory',
    'Azure_AD':     'azure_active_directory',
    'Salesforce':   'salesforce_crm',
    'EMAIL':        'corporate_email',
    'PROD_DB':      'production_database',
    'AWS_IAM':      'aws_iam_console',
    'ServiceNow':   'servicenow_portal',
    'JIRA':         'jira_project_tracker',
    'GitHub':       'github_repositories',
    'Confluence':   'confluence_wiki',
    'SAP':          'sap_erp',
    'Workday':      'workday_hr',
    'Slack':        'slack_workspace',
    'Zoom':         'zoom_meetings',
}

RESOURCE_TO_ASSET = {
    'Customer_Vault':     'production_database',
    'File_Share':         'corporate_file_share',
    'HR_System':          'workday_hr',
    'HRIS':               'workday_hr',
    'Finance_DB':         'sap_erp',
    'GL_System':          'sap_erp',
    'CRM':                'salesforce_crm',
    'Admin_Panel':        'admin_panel',
    'Admin_Console':      'admin_panel',
    'Email_Server':       'corporate_email',
    'Cloud_Storage':      'aws_iam_console',
    'Code_Repository':    'github_repositories',
    'Analytics_DB':       'analytics_database',
    'BI_Tool':            'analytics_database',
}


def derive_destination(action, username, time_class, rng=None):
    r = rng if rng is not None else random
    if action == 'export_data':
        roll = r.random()
        if roll < 0.10:
            return 'USB'
        elif roll < 0.20:
            return f"{username}@gmail.com"
        return 'INTERNAL'
    return 'INTERNAL'


def derive_access_method(action, source_ip):
    if action == 'api_call':
        return 'API'
    elif action == 'admin_operation':
        return 'CLI'
    elif action == 'sql_query':
        return 'DIRECT_SQL'
    return 'WEB_CONSOLE'


def systems_to_approved_assets(systems_str):
    if not systems_str or str(systems_str).strip() == '':
        return ['corporate_file_share']
    parts = [p.strip() for p in str(systems_str).split('|') if p.strip()]
    return [SYSTEMS_TO_ASSETS.get(p, p.lower().replace(' ', '_')) for p in parts]


def tenure_months_from_hire(hire_date_str):
    s = str(hire_date_str or '').strip()
    for fmt in ('%Y-%m-%d', '%d-%m-%Y', '%Y/%m/%d', '%d/%m/%Y'):
        try:
            hire = datetime.strptime(s, fmt)
            delta = datetime.now() - hire
            return max(1, int(delta.days / 30))
        except ValueError:
            continue
    return 12


def derive_rowcount(query_type, sensitivity, rng=None):
    r = rng if rng is not None else random
    base = BASE_ROWCOUNTS.get((query_type, sensitivity), 300)
    noise = r.gauss(0, base * 0.25)
    return max(10, int(base + noise))


def run_import():
    rng = random.Random(42)

    with open(LOGS_CSV, 'r', encoding='utf-8-sig', newline='') as f:
        logs_rows = list(csv.DictReader(f))
    with open(PROFILES_CSV, 'r', encoding='utf-8-sig', newline='') as f:
        profile_rows = list(csv.DictReader(f))

    users = []
    for row in profile_rows:
        approved = systems_to_approved_assets(row.get('systems_access', ''))
        tenure = tenure_months_from_hire(row.get('hire_date', ''))
        priv = str(row.get('privilege_level', 'user'))
        if priv in ('admin', 'service-account'):
            typical_hours = list(range(0, 24, 3))
        else:
            typical_hours = list(range(8, 18))

        users.append({
            'user_id': row['user_id'],
            'username': row['username'],
            'department': row['department'],
            'role': row.get('job_title', 'Employee'),
            'tenure_months': tenure,
            'approved_data_assets': approved,
            'typical_access_hours': typical_hours,
            'avg_queries_per_day': float(rng.randint(8, 35)),
            'avg_rowcount_per_query': float(rng.randint(150, 1200)),
        })

    database.clear_db()
    database.save_users(users)
    users_dict = database.get_users_dict()
    uid_to_dept = {u['user_id']: u['department'] for u in users}

    raw_logs = []
    for row in logs_rows:
        action = str(row.get('action', 'sql_query')).strip().lower()
        query_type = ACTION_TO_QUERY_TYPE.get(action, 'SELECT')
        sensitivity = SENSITIVITY_MAP.get(
            str(row.get('resource_sensitivity', 'low')).strip().lower(), 'LOW'
        )
        resource = str(row.get('resource', 'unknown_resource')).strip()
        data_asset = RESOURCE_TO_ASSET.get(resource, resource.lower().replace(' ', '_'))
        user_id = str(row['user_id']).strip()
        username = str(row['username']).strip()
        department = uid_to_dept.get(user_id, 'Unknown')
        rowcount = derive_rowcount(query_type, sensitivity, rng=rng)
        destination = derive_destination(action, username, '', rng=rng)
        access_meth = derive_access_method(action, row.get('source_ip', ''))
        ts = detection_engine.normalize_timestamp(row['timestamp'])

        raw_logs.append({
            'timestamp': ts,
            'user_id': user_id,
            'username': username,
            'department': department,
            'data_asset': data_asset,
            'data_sensitivity': sensitivity,
            'query_type': query_type,
            'rowcount': rowcount,
            'access_method': access_meth,
            'destination': destination,
        })

    baselines = detection_engine.compute_baselines_from_logs(raw_logs, users_dict)
    database.save_baselines(baselines)
    baselines_dict = database.get_user_baselines_dict()

    iso_forest = detection_engine.train_isolation_forest(raw_logs)

    raw_logs.sort(key=lambda x: x['timestamp'])
    iso_preds = detection_engine.predict_isolation_forest_batch(iso_forest, raw_logs)
    prior_access_set = set()
    evaluated_logs = []

    for log, pred in zip(raw_logs, iso_preds):
        ev = detection_engine.evaluate_log(
            log=log,
            users_dict=users_dict,
            baselines_dict=baselines_dict,
            iso_forest_model=iso_forest,
            prior_access_set=prior_access_set,
            iso_pred=pred,
        )
        evaluated_logs.append(ev)
        prior_access_set.add((log['user_id'], log['data_asset']))

    database.save_logs(evaluated_logs)
    return len(evaluated_logs)


if __name__ == '__main__':
    count = run_import()
    print(f"Imported {count:,} records successfully.")
