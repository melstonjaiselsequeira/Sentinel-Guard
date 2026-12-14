import os
import csv
import io
import json
from collections import defaultdict
from flask import Flask, jsonify, request, send_file, send_from_directory
from flask_cors import CORS

import database
import detection_engine
import report_generator
import import_dataset

app = Flask(__name__)
CORS(app)

# Initialize DB and auto-seed sample data if empty (useful on fresh serverless cold starts)
database.init_db()
try:
    _conn = database.get_db_connection()
    _count = _conn.execute("SELECT COUNT(*) FROM access_logs").fetchone()[0]
    _conn.close()
    if _count == 0 and os.path.exists(import_dataset.LOGS_CSV):
        import_dataset.run_import()
except Exception:
    pass

ALLOWED_ALERT_STATUSES = {
    'OPEN',
    'UNDER_INVESTIGATION',
    'ESCALATED',
    'CLOSED_RESOLVED',
    'CLOSED_FALSE_POSITIVE',
}


def _fetch_all_dicts(conn, query, params=()):
    cursor = conn.cursor()
    cursor.execute(query, params)
    return [dict(r) for r in cursor.fetchall()]


@app.route('/api/health', methods=['GET'])
def health_check():
    return jsonify({'status': 'ok'})


@app.route('/api/ingest/logs', methods=['POST'])
def ingest_logs():
    if 'file' not in request.files:
        return jsonify({'error': 'No file uploaded'}), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400

    try:
        stream = io.StringIO(file.stream.read().decode("utf-8-sig"), newline=None)
        reader = csv.DictReader(stream)

        users_dict = database.get_users_dict()
        baselines_dict = database.get_user_baselines_dict()

        conn = database.get_db_connection()
        db_logs = _fetch_all_dicts(conn, "SELECT * FROM access_logs")
        conn.close()

        iso_forest = None
        if len(db_logs) > 20:
            iso_forest = detection_engine.train_isolation_forest(db_logs)

        prior_access_set = {(row['user_id'], row['data_asset']) for row in db_logs}

        rows_list = list(reader)
        if not rows_list:
            return jsonify({'error': 'CSV file is empty'}), 400

        first_row_keys = set(rows_list[0].keys())
        is_alternate_schema = 'action' in first_row_keys and 'resource' in first_row_keys

        normalized_rows = []
        for row in rows_list:
            if is_alternate_schema:
                action = str(row.get('action', 'sql_query')).strip().lower()
                sensitivity = import_dataset.SENSITIVITY_MAP.get(
                    str(row.get('resource_sensitivity', 'low')).strip().lower(), 'LOW'
                )
                resource = str(row.get('resource', 'unknown')).strip()
                user_id = str(row.get('user_id', '')).strip()
                u_info = users_dict.get(user_id, {})
                q_type = import_dataset.ACTION_TO_QUERY_TYPE.get(action, 'SELECT')
                norm_row = {
                    'timestamp':        detection_engine.normalize_timestamp(row['timestamp']),
                    'user_id':          user_id,
                    'username':         str(row.get('username', '')).strip(),
                    'department':       u_info.get('department', 'Unknown'),
                    'data_asset':       import_dataset.RESOURCE_TO_ASSET.get(resource, resource.lower().replace(' ', '_')),
                    'data_sensitivity': sensitivity,
                    'query_type':       q_type,
                    'rowcount':         import_dataset.derive_rowcount(q_type, sensitivity),
                    'access_method':    import_dataset.derive_access_method(action, row.get('source_ip', '')),
                    'destination':      import_dataset.derive_destination(action, row.get('username', ''), ''),
                }
            else:
                required_cols = [
                    'timestamp', 'user_id', 'username', 'department', 'data_asset',
                    'data_sensitivity', 'query_type', 'rowcount', 'access_method', 'destination'
                ]
                if not all(col in row for col in required_cols):
                    return jsonify({'error': f'Missing columns in CSV. Required: {required_cols}'}), 400
                norm_row = dict(row)
                norm_row['timestamp'] = detection_engine.normalize_timestamp(row['timestamp'])
            normalized_rows.append(norm_row)

        iso_preds = detection_engine.predict_isolation_forest_batch(iso_forest, normalized_rows)
        evaluated_logs = []
        for norm_row, pred in zip(normalized_rows, iso_preds):
            eval_log = detection_engine.evaluate_log(
                log=norm_row,
                users_dict=users_dict,
                baselines_dict=baselines_dict,
                iso_forest_model=iso_forest,
                prior_access_set=prior_access_set,
                iso_pred=pred
            )
            evaluated_logs.append(eval_log)
            prior_access_set.add((norm_row['user_id'], norm_row['data_asset']))

        if evaluated_logs:
            database.save_logs(evaluated_logs)

        return jsonify({
            'success': True,
            'message': f'Successfully ingested and analyzed {len(evaluated_logs)} access logs.',
            'count': len(evaluated_logs)
        })

    except Exception as e:
        return jsonify({'error': f'Failed to process CSV file: {str(e)}'}), 500


@app.route('/api/ingest/profiles', methods=['POST'])
def ingest_profiles():
    if 'file' not in request.files:
        return jsonify({'error': 'No file uploaded'}), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400

    try:
        stream = io.StringIO(file.stream.read().decode("utf-8-sig"), newline=None)
        reader = csv.DictReader(stream)

        users_list = []
        required_cols = [
            'user_id', 'username', 'department', 'role', 'tenure_months',
            'approved_data_assets', 'typical_access_hours',
            'avg_queries_per_day', 'avg_rowcount_per_query'
        ]
        for row in reader:
            if not all(col in row for col in required_cols):
                return jsonify({'error': f'Missing columns. Required: {required_cols}'}), 400

            try:
                approved = json.loads(row['approved_data_assets'])
            except Exception:
                cleaned = row['approved_data_assets'].strip().strip('[]')
                approved = [x.strip().strip('"\'') for x in cleaned.split(',') if x.strip()]

            try:
                typical = json.loads(row['typical_access_hours'])
            except Exception:
                cleaned = row['typical_access_hours'].strip().strip('[]')
                typical = [int(x.strip()) for x in cleaned.split(',') if x.strip()]

            users_list.append({
                'user_id': row['user_id'],
                'username': row['username'],
                'department': row['department'],
                'role': row['role'],
                'tenure_months': int(row['tenure_months']),
                'approved_data_assets': approved,
                'typical_access_hours': typical,
                'avg_queries_per_day': float(row['avg_queries_per_day']),
                'avg_rowcount_per_query': float(row['avg_rowcount_per_query'])
            })

        if users_list:
            database.save_users(users_list)

            conn = database.get_db_connection()
            logs_list = _fetch_all_dicts(conn, "SELECT * FROM access_logs")
            conn.close()

            users_dict = database.get_users_dict()
            if logs_list:
                baselines = detection_engine.compute_baselines_from_logs(logs_list, users_dict)
                database.save_baselines(baselines)

        return jsonify({
            'success': True,
            'message': f'Successfully ingested and registered {len(users_list)} user profiles.',
            'count': len(users_list)
        })

    except Exception as e:
        return jsonify({'error': f'Failed to process user profile CSV: {str(e)}'}), 500


@app.route('/api/dashboard/summary', methods=['GET'])
def get_summary():
    try:
        conn = database.get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM access_logs")
        total_events = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM users")
        total_users = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM access_logs WHERE risk_score > 25")
        anomalies_detected = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM access_logs WHERE severity = 'CRITICAL'")
        critical_alerts = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(DISTINCT user_id) FROM access_logs WHERE severity IN ('HIGH', 'CRITICAL')")
        high_risk_users = cursor.fetchone()[0]

        conn.close()

        return jsonify({
            'total_events': total_events,
            'total_users': total_users,
            'anomalies_detected': anomalies_detected,
            'critical_alerts': critical_alerts,
            'high_risk_users': high_risk_users
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/dashboard/charts', methods=['GET'])
def get_charts_data():
    try:
        conn = database.get_db_connection()

        risk_trend = _fetch_all_dicts(conn, '''
            SELECT SUBSTR(timestamp, 1, 10) as date,
                   COUNT(*) as total_events,
                   SUM(CASE WHEN severity IN ('HIGH', 'CRITICAL') THEN 1 ELSE 0 END) as high_risk_alerts,
                   ROUND(AVG(risk_score), 1) as avg_risk
            FROM access_logs
            GROUP BY date
            ORDER BY date ASC
        ''')

        dept_alerts = _fetch_all_dicts(conn, '''
            SELECT department,
                   SUM(CASE WHEN severity = 'LOW' THEN 1 ELSE 0 END) as low,
                   SUM(CASE WHEN severity = 'MEDIUM' THEN 1 ELSE 0 END) as medium,
                   SUM(CASE WHEN severity = 'HIGH' THEN 1 ELSE 0 END) as high,
                   SUM(CASE WHEN severity = 'CRITICAL' THEN 1 ELSE 0 END) as critical,
                   COUNT(*) as total
            FROM access_logs
            GROUP BY department
        ''')

        severity_dist = _fetch_all_dicts(conn, '''
            SELECT severity as name, COUNT(*) as value
            FROM access_logs
            GROUP BY severity
        ''')

        top_users = _fetch_all_dicts(conn, '''
            SELECT username, department,
                   MAX(risk_score) as max_score,
                   ROUND(AVG(risk_score), 1) as avg_score,
                   COUNT(*) as event_count
            FROM access_logs
            GROUP BY user_id, username, department
            ORDER BY max_score DESC
            LIMIT 5
        ''')

        top_assets = _fetch_all_dicts(conn, '''
            SELECT data_asset as name, COUNT(*) as count
            FROM access_logs
            WHERE data_sensitivity IN ('HIGH', 'CRITICAL')
            GROUP BY data_asset
            ORDER BY count DESC
            LIMIT 5
        ''')

        logs = _fetch_all_dicts(conn, "SELECT department, timestamp, risk_score FROM access_logs")
        conn.close()

        bucket_totals = defaultdict(lambda: [0.0, 0])
        for row in logs:
            h = detection_engine.parse_hour_from_timestamp(row['timestamp'])
            if 0 <= h <= 5:
                bucket = 'Night (00-05)'
            elif 6 <= h <= 11:
                bucket = 'Morning (06-11)'
            elif 12 <= h <= 17:
                bucket = 'Afternoon (12-17)'
            else:
                bucket = 'Evening (18-23)'
            key = (row['department'], bucket)
            bucket_totals[key][0] += float(row['risk_score'])
            bucket_totals[key][1] += 1

        heatmap_data = [
            {
                'department': dept,
                'hour_bucket': bucket,
                'risk_score': round(total / count, 2),
            }
            for (dept, bucket), (total, count) in sorted(bucket_totals.items())
        ]

        return jsonify({
            'risk_trend': risk_trend,
            'department_alerts': dept_alerts,
            'severity_dist': severity_dist,
            'top_users': top_users,
            'top_assets': top_assets,
            'heatmap_data': heatmap_data
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/departments', methods=['GET'])
def get_departments():
    try:
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT DISTINCT department
            FROM access_logs
            WHERE department IS NOT NULL AND department != ''
            ORDER BY department ASC
        """)
        rows = cursor.fetchall()
        conn.close()
        return jsonify([r['department'] for r in rows])
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/alerts', methods=['GET'])
def get_alerts():
    try:
        severity = request.args.get('severity')
        department = request.args.get('department')
        user = request.args.get('user')
        search = request.args.get('search')
        start_date = request.args.get('startDate')
        end_date = request.args.get('endDate')
        sort_by = request.args.get('sort', 'timestamp')
        limit = request.args.get('limit', type=int)

        iso_date_expr = (
            "CASE WHEN SUBSTR(timestamp, 5, 1) = '-' "
            "THEN SUBSTR(timestamp, 1, 10) "
            "ELSE (SUBSTR(timestamp, 7, 4) || '-' || SUBSTR(timestamp, 4, 2) || '-' || SUBSTR(timestamp, 1, 2)) END"
        )

        query = "SELECT id, timestamp, username, department, data_asset, risk_score, severity, status FROM access_logs WHERE 1=1"
        params = []

        if severity:
            query += " AND severity = ?"
            params.append(severity)
        if department:
            query += " AND department = ?"
            params.append(department)
        if user:
            query += " AND username LIKE ?"
            params.append(f"%{user}%")
        if start_date:
            query += f" AND ({iso_date_expr}) >= ?"
            params.append(start_date)
        if end_date:
            query += f" AND ({iso_date_expr}) <= ?"
            params.append(end_date)
        if search:
            query += " AND (username LIKE ? OR department LIKE ? OR data_asset LIKE ? OR destination LIKE ?)"
            search_param = f"%{search}%"
            params.extend([search_param, search_param, search_param, search_param])

        if sort_by == 'risk_score':
            query += " ORDER BY risk_score DESC, timestamp DESC"
        else:
            query += " ORDER BY timestamp DESC, risk_score DESC"

        if limit and limit > 0:
            query += " LIMIT ?"
            params.append(limit)

        conn = database.get_db_connection()
        alerts = _fetch_all_dicts(conn, query, params)
        conn.close()
        return jsonify(alerts)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/alerts/<int:alert_id>', methods=['GET'])
def get_alert_detail(alert_id):
    try:
        conn = database.get_db_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM access_logs WHERE id = ?", (alert_id,))
        log_row = cursor.fetchone()
        if not log_row:
            conn.close()
            return jsonify({'error': 'Alert not found'}), 404

        cursor.execute("SELECT * FROM users WHERE user_id = ?", (log_row['user_id'],))
        user_row = cursor.fetchone()

        cursor.execute("SELECT * FROM user_baselines WHERE user_id = ?", (log_row['user_id'],))
        baseline_row = cursor.fetchone()
        conn.close()

        baseline_data = None
        if baseline_row:
            baseline_data = {
                'typical_hours': json.loads(baseline_row['typical_hours']),
                'avg_queries': baseline_row['avg_queries'],
                'std_queries': baseline_row['std_queries'],
                'avg_rowcount': baseline_row['avg_rowcount'],
                'std_rowcount': baseline_row['std_rowcount'],
                'top_assets': json.loads(baseline_row['top_assets']),
                'top_destinations': json.loads(baseline_row['top_destinations'])
            }

        user_data = None
        if user_row:
            user_data = {
                'user_id': user_row['user_id'],
                'username': user_row['username'],
                'department': user_row['department'],
                'role': user_row['role'],
                'tenure_months': user_row['tenure_months'],
                'approved_data_assets': json.loads(user_row['approved_data_assets']) if user_row['approved_data_assets'] else []
            }

        alert_detail = {
            'id': log_row['id'],
            'timestamp': log_row['timestamp'],
            'user_id': log_row['user_id'],
            'username': log_row['username'],
            'department': log_row['department'],
            'data_asset': log_row['data_asset'],
            'data_sensitivity': log_row['data_sensitivity'],
            'query_type': log_row['query_type'],
            'rowcount': log_row['rowcount'],
            'access_method': log_row['access_method'],
            'destination': log_row['destination'],
            'risk_score': log_row['risk_score'],
            'severity': log_row['severity'],
            'rules_violated': json.loads(log_row['rules_violated']) if log_row['rules_violated'] else [],
            'anomalies_detected': json.loads(log_row['anomalies_detected']) if log_row['anomalies_detected'] else [],
            'ai_narrative': log_row['ai_narrative'],
            'status': log_row['status'],
            'user_profile': user_data,
            'user_baseline': baseline_data
        }
        return jsonify(alert_detail)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/alerts/<int:alert_id>/action', methods=['POST'])
def take_alert_action(alert_id):
    try:
        data = request.get_json(silent=True) or {}
        new_status = data.get('status')

        if not new_status:
            return jsonify({'error': 'Status is required'}), 400
        if new_status not in ALLOWED_ALERT_STATUSES:
            return jsonify({'error': f'Invalid status. Allowed: {sorted(ALLOWED_ALERT_STATUSES)}'}), 400

        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("UPDATE access_logs SET status = ? WHERE id = ?", (new_status, alert_id))
        if cursor.rowcount == 0:
            conn.close()
            return jsonify({'error': 'Alert not found'}), 404

        conn.commit()
        conn.close()
        return jsonify({'success': True, 'message': f'Alert status updated to {new_status}'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/alerts/<int:alert_id>/pdf', methods=['GET'])
def download_pdf(alert_id):
    try:
        pdf_filename = f"incident_report_{alert_id}.pdf"
        pdf_buffer = io.BytesIO()
        report_generator.generate_pdf_report(alert_id, pdf_buffer)
        pdf_buffer.seek(0)
        return send_file(
            pdf_buffer,
            as_attachment=True,
            download_name=pdf_filename,
            mimetype='application/pdf'
        )
    except ValueError as e:
        return jsonify({'error': str(e)}), 404
    except Exception as e:
        return jsonify({'error': f'Failed to generate PDF: {str(e)}'}), 500


@app.route('/api/import-dataset', methods=['POST'])
def import_sample_dataset():
    try:
        import_dataset.run_import()
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM access_logs")
        total_events = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM users")
        total_users = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM access_logs WHERE severity IN ('HIGH','CRITICAL')")
        high_risk = cursor.fetchone()[0]
        conn.close()
        return jsonify({
            'success': True,
            'message': f'Successfully imported sample dataset: {total_events:,} events from {total_users} users.',
            'total_events': total_events,
            'total_users': total_users,
            'high_risk_alerts': high_risk
        })
    except Exception as e:
        return jsonify({'error': f'Dataset import failed: {str(e)}'}), 500


@app.route('/api/refresh-analysis', methods=['POST'])
def refresh_analysis():
    try:
        conn = database.get_db_connection()
        db_logs = _fetch_all_dicts(conn, """
            SELECT id, timestamp, user_id, username, department, data_asset,
                   data_sensitivity, query_type, rowcount, access_method,
                   destination, status
            FROM access_logs
        """)
        conn.close()

        if not db_logs:
            return jsonify({'success': True, 'message': 'No logs in database to analyze.'})

        for row in db_logs:
            row['timestamp'] = detection_engine.normalize_timestamp(row['timestamp'])

        users_dict = database.get_users_dict()
        baselines = detection_engine.compute_baselines_from_logs(db_logs, users_dict)
        database.save_baselines(baselines)
        baselines_dict = database.get_user_baselines_dict()

        iso_forest = detection_engine.train_isolation_forest(db_logs)

        db_logs.sort(key=lambda r: r['timestamp'])
        iso_preds = detection_engine.predict_isolation_forest_batch(iso_forest, db_logs)

        evaluated_logs = []
        prior_access_set = set()
        for row, pred in zip(db_logs, iso_preds):
            eval_log = detection_engine.evaluate_log(
                log=row,
                users_dict=users_dict,
                baselines_dict=baselines_dict,
                iso_forest_model=iso_forest,
                prior_access_set=prior_access_set,
                iso_pred=pred
            )
            eval_log['id'] = int(row['id'])
            eval_log['status'] = row['status']
            evaluated_logs.append(eval_log)
            prior_access_set.add((row['user_id'], row['data_asset']))

        database.update_evaluated_logs(evaluated_logs)

        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM access_logs")
        total_events = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM access_logs WHERE severity IN ('HIGH','CRITICAL')")
        high_risk = cursor.fetchone()[0]
        conn.close()

        return jsonify({
            'success': True,
            'message': 'Successfully recalculated baselines, retrained anomaly models, and refreshed score parameters.',
            'total_events': total_events,
            'high_risk_alerts': high_risk
        })
    except Exception as e:
        return jsonify({'error': f'Failed to refresh analysis: {str(e)}'}), 500


FRONTEND_DIST = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'frontend', 'dist'))


@app.route('/', defaults={'path': ''})
@app.route('/<path:path>')
def serve_frontend(path):
    """Serve built React frontend when present (used for single-service Render/Docker deploys)."""
    if path.startswith('api/'):
        return jsonify({'error': 'Not found'}), 404
    if os.path.isdir(FRONTEND_DIST):
        if path:
            candidate = os.path.abspath(os.path.join(FRONTEND_DIST, path))
            if candidate.startswith(FRONTEND_DIST + os.sep) and os.path.isfile(candidate):
                return send_from_directory(FRONTEND_DIST, path)
        index_file = os.path.join(FRONTEND_DIST, 'index.html')
        if os.path.isfile(index_file):
            return send_from_directory(FRONTEND_DIST, 'index.html')
    return jsonify({'status': 'ok', 'message': 'SentinelGuard API is running'})


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
