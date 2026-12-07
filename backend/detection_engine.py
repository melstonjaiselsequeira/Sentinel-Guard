import json
import math
import random
import statistics
from collections import Counter, defaultdict
from datetime import datetime

# Rule Weights
RULE_WEIGHTS = {
    "Off-hours Access": 15,
    "Restricted Data Access": 20,
    "Bulk Export (>10k rows)": 25,
    "External Email Destination": 20,
    "USB Destination": 25,
    "Non-Approved Asset Access": 15,
    "Cross-Department Access": 15,
    "First-Time Sensitive Access": 15
}

TIMESTAMP_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%d-%m-%Y %H:%M:%S",
    "%d-%m-%Y %H:%M",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
)

SENS_MAP = {'LOW': 1, 'MEDIUM': 2, 'HIGH': 3, 'CRITICAL': 4}
QUERY_MAP = {'SELECT': 1, 'UPDATE': 2, 'DELETE': 3, 'INSERT': 4, 'EXPORT': 5, 'API': 2}


def parse_timestamp(ts_str):
    if ts_str is None:
        return None
    s = str(ts_str).strip()
    if not s:
        return None
    for fmt in TIMESTAMP_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def normalize_timestamp(ts_str):
    """Normalize supported timestamp strings to canonical ISO 'YYYY-MM-DD HH:MM:SS'."""
    dt = parse_timestamp(ts_str)
    if dt is not None:
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    return str(ts_str).strip()


def parse_hour_from_timestamp(ts_str):
    dt = parse_timestamp(ts_str)
    return dt.hour if dt is not None else 12


def is_external_email(dest):
    dest_lower = str(dest).lower()
    if '@' in dest_lower:
        external_domains = [
            'gmail.com', 'yahoo.com', 'outlook.com', 'hotmail.com',
            'icloud.com', 'protonmail.com', 'mail.com'
        ]
        for domain in external_domains:
            if domain in dest_lower:
                return True
        if 'sentinelguard.internal' not in dest_lower and 'company.com' not in dest_lower:
            return True
    return False


def is_usb_dest(dest):
    dest_lower = str(dest).lower()
    return any(
        keyword in dest_lower
        for keyword in ['usb', 'removable', 'external drive', 'thumb drive', 'flash drive', 'd:\\', 'e:\\']
    )


def is_cross_department(user_dept, asset_name):
    if not user_dept or not asset_name:
        return False

    asset_lower = str(asset_name).lower()
    user_dept_lower = str(user_dept).lower()
    departments = [
        'finance', 'hr', 'sales', 'engineering', 'marketing',
        'legal', 'executive', 'operations', 'support'
    ]
    for dept in departments:
        if dept in asset_lower and dept != user_dept_lower:
            return True
    return False


# ─── Lightweight Pure-Python Isolation Forest (Vercel-friendly, zero NumPy/SciPy) ───

def _c_factor(n):
    """Average path length of unsuccessful search in a BST of n items."""
    if n <= 1:
        return 0.0
    if n == 2:
        return 1.0
    return 2.0 * (math.log(n - 1) + 0.5772156649) - (2.0 * (n - 1) / n)


class _IsolationNode:
    __slots__ = ('split_attr', 'split_val', 'left', 'right', 'size')

    def __init__(self, split_attr=None, split_val=None, left=None, right=None, size=0):
        self.split_attr = split_attr
        self.split_val = split_val
        self.left = left
        self.right = right
        self.size = size


def _build_tree(samples, depth, max_depth, rng):
    n = len(samples)
    if depth >= max_depth or n <= 1:
        return _IsolationNode(size=n)

    n_features = len(samples[0])
    attrs = list(range(n_features))
    rng.shuffle(attrs)

    for attr in attrs:
        col_vals = [row[attr] for row in samples]
        min_v = min(col_vals)
        max_v = max(col_vals)
        if min_v < max_v:
            split_val = rng.uniform(min_v, max_v)
            left_samples = [row for row in samples if row[attr] < split_val]
            right_samples = [row for row in samples if row[attr] >= split_val]
            if left_samples and right_samples:
                return _IsolationNode(
                    split_attr=attr,
                    split_val=split_val,
                    left=_build_tree(left_samples, depth + 1, max_depth, rng),
                    right=_build_tree(right_samples, depth + 1, max_depth, rng),
                    size=n,
                )

    return _IsolationNode(size=n)


def _path_length(point, node, depth=0):
    if node.left is None or node.right is None:
        return depth + _c_factor(node.size)
    if point[node.split_attr] < node.split_val:
        return _path_length(point, node.left, depth + 1)
    return _path_length(point, node.right, depth + 1)


class PureIsolationForest:
    """Pure-Python Isolation Forest compatible with serverless environments."""

    def __init__(self, n_estimators=60, max_samples=256, contamination=0.05, random_state=42):
        self.n_estimators = n_estimators
        self.max_samples = max_samples
        self.contamination = contamination
        self.random_state = random_state
        self.trees = []
        self.sample_size = 0
        self.threshold = 0.6

    def fit(self, X):
        rng = random.Random(self.random_state)
        n = len(X)
        self.sample_size = min(self.max_samples, n)
        max_depth = max(1, int(math.ceil(math.log2(max(2, self.sample_size)))))
        self.trees = []

        for _ in range(self.n_estimators):
            subset = rng.sample(X, self.sample_size) if n > self.sample_size else list(X)
            self.trees.append(_build_tree(subset, 0, max_depth, rng))

        scores = [self._score_point(p) for p in X]
        scores_sorted = sorted(scores)
        idx = min(n - 1, max(0, int((1.0 - self.contamination) * n)))
        self.threshold = scores_sorted[idx]
        return self

    def _score_point(self, point):
        c = _c_factor(self.sample_size)
        if c <= 0:
            return 0.5
        avg_len = sum(_path_length(point, t) for t in self.trees) / len(self.trees)
        return 2.0 ** (-avg_len / c)

    def predict(self, X):
        return [-1 if self._score_point(p) >= self.threshold else 1 for p in X]


def _extract_features(log):
    return [
        float(parse_hour_from_timestamp(log['timestamp'])),
        float(int(log['rowcount'])),
        float(SENS_MAP.get(str(log.get('data_sensitivity', 'LOW')).upper(), 1)),
        float(QUERY_MAP.get(str(log.get('query_type', 'SELECT')).upper(), 1)),
    ]


def compute_baselines_from_logs(logs_list, users_dict):
    """
    Computes baseline statistics for users based on a list of log dicts.
    """
    baselines = []
    by_user = defaultdict(list)
    for log in logs_list:
        by_user[log['user_id']].append(log)

    for user_id, group in by_user.items():
        total_logs = len(group)
        hours = [parse_hour_from_timestamp(l['timestamp']) for l in group]
        hour_counts = Counter(hours)
        typical_hours = [int(h) for h, count in hour_counts.items() if (count / total_logs) > 0.05]
        if not typical_hours:
            typical_hours = list(range(8, 18))

        # Daily queries
        date_counts = Counter(str(l['timestamp'])[:10] for l in group)
        daily_vals = list(date_counts.values())
        avg_queries = float(sum(daily_vals) / len(daily_vals)) if daily_vals else 1.0
        std_queries = float(statistics.stdev(daily_vals)) if len(daily_vals) > 1 else 1.0
        if std_queries == 0:
            std_queries = 1.0

        # Rowcounts
        rowcounts = [int(l['rowcount']) for l in group]
        avg_rowcount = float(sum(rowcounts) / len(rowcounts)) if rowcounts else 100.0
        std_rowcount = float(statistics.stdev(rowcounts)) if len(rowcounts) > 1 else 100.0
        if std_rowcount == 0:
            std_rowcount = 100.0

        # Top assets
        asset_counts = Counter(str(l['data_asset']) for l in group).most_common(5)
        top_assets = [{"asset": k, "count": int(v)} for k, v in asset_counts]

        # Top destinations
        dest_counts = Counter(str(l['destination']) for l in group).most_common(5)
        top_destinations = [{"destination": k, "count": int(v)} for k, v in dest_counts]

        baselines.append({
            'user_id': user_id,
            'typical_hours': typical_hours,
            'avg_queries': avg_queries,
            'std_queries': std_queries,
            'avg_rowcount': avg_rowcount,
            'std_rowcount': std_rowcount,
            'top_assets': top_assets,
            'top_destinations': top_destinations
        })

    # Add defaults for users with no logs
    for user_id, u_info in users_dict.items():
        if user_id not in by_user:
            typical_hours = u_info.get('typical_access_hours', list(range(8, 18)))
            if isinstance(typical_hours, str):
                typical_hours = json.loads(typical_hours)

            avg_q = float(u_info.get('avg_queries_per_day', 10))
            avg_r = float(u_info.get('avg_rowcount_per_query', 500))
            baselines.append({
                'user_id': user_id,
                'typical_hours': typical_hours,
                'avg_queries': avg_q,
                'std_queries': avg_q * 0.3,
                'avg_rowcount': avg_r,
                'std_rowcount': avg_r * 0.4,
                'top_assets': [{"asset": a, "count": 1} for a in u_info.get('approved_data_assets', [])[:2]],
                'top_destinations': [{"destination": "INTERNAL", "count": 1}]
            })

    return baselines


def train_isolation_forest(logs_list):
    """
    Trains the Pure-Python Isolation Forest on numeric features derived from logs.
    """
    if not logs_list or len(logs_list) < 20:
        return None

    X = [_extract_features(log) for log in logs_list]
    model = PureIsolationForest(n_estimators=60, max_samples=256, contamination=0.05, random_state=42)
    model.fit(X)
    return model


def predict_isolation_forest_batch(iso_forest_model, logs_list):
    """Batch-predict Isolation Forest anomaly labels (-1 or 1) for a list of log dicts."""
    if iso_forest_model is None or not logs_list:
        return [1] * len(logs_list)
    X = [_extract_features(log) for log in logs_list]
    return iso_forest_model.predict(X)


def evaluate_log(log, users_dict, baselines_dict, iso_forest_model=None, prior_access_set=None, iso_pred=None):
    """
    Evaluates a single log event and calculates rule matches, anomalies, risk score, severity, and AI narrative.
    """
    user_id = log['user_id']
    username = log['username']
    department = log['department']
    data_asset = log['data_asset']
    sensitivity = log['data_sensitivity']
    query_type = log['query_type']
    rowcount = int(log['rowcount'])
    destination = log['destination']
    timestamp = log['timestamp']

    u_info = users_dict.get(user_id, {})
    baseline = baselines_dict.get(user_id, {})

    if not baseline:
        typical_hours = list(range(8, 18))
        avg_rowcount = 500.0
        std_rowcount = 200.0
        approved_assets = []
    else:
        typical_hours = baseline.get('typical_hours', list(range(8, 18)))
        avg_rowcount = baseline.get('avg_rowcount', 500.0)
        std_rowcount = baseline.get('std_rowcount', 200.0)
        approved_assets = [a['asset'] for a in baseline.get('top_assets', [])]

    hour = parse_hour_from_timestamp(timestamp)

    # --- 1. Rule-Based Evaluation ---
    rules_violated = []

    if hour not in typical_hours:
        rules_violated.append("Off-hours Access")

    if sensitivity in ['HIGH', 'CRITICAL']:
        rules_violated.append("Restricted Data Access")

    if rowcount > 10000:
        rules_violated.append("Bulk Export (>10k rows)")

    if is_external_email(destination):
        rules_violated.append("External Email Destination")

    if is_usb_dest(destination):
        rules_violated.append("USB Destination")

    profile_approved = u_info.get('approved_data_assets', [])
    if isinstance(profile_approved, str):
        try:
            profile_approved = json.loads(profile_approved)
        except Exception:
            profile_approved = []

    if data_asset not in profile_approved and data_asset not in approved_assets:
        rules_violated.append("Non-Approved Asset Access")

    if is_cross_department(department, data_asset):
        rules_violated.append("Cross-Department Access")

    is_first_time = False
    if prior_access_set is not None and (user_id, data_asset) not in prior_access_set:
        is_first_time = True

    if is_first_time and sensitivity in ['HIGH', 'CRITICAL']:
        rules_violated.append("First-Time Sensitive Access")

    rule_points = sum(RULE_WEIGHTS[r] for r in rules_violated)
    rule_score = min(100, rule_points * 1.5)

    # --- 2. Statistical Anomaly Evaluation ---
    anomalies_detected = []
    statistical_points = 0

    z_rowcount = (rowcount - avg_rowcount) / std_rowcount if std_rowcount > 0 else 0
    if z_rowcount > 3.0:
        anomalies_detected.append("Abnormal Row Count (Z-Score: {:.2f})".format(z_rowcount))
        statistical_points += 30
    elif z_rowcount > 2.0:
        anomalies_detected.append("Elevated Row Count (Z-Score: {:.2f})".format(z_rowcount))
        statistical_points += 15

    if avg_rowcount > 0 and rowcount > max(5000, avg_rowcount * 5.0):
        anomalies_detected.append("Extreme Volume Spike ({:.1f}x baseline)".format(rowcount / avg_rowcount))
        statistical_points += 20

    if hour not in typical_hours:
        min_dist = min(abs(hour - th) for th in typical_hours) if typical_hours else 12
        if min_dist >= 4:
            anomalies_detected.append("Unusual Access Time ({} hrs offset)".format(min_dist))
            statistical_points += 25

    if iso_pred is not None:
        if iso_pred == -1:
            anomalies_detected.append("Multi-Dimensional Behavior Anomaly (Isolation Forest)")
            statistical_points += 40
    elif iso_forest_model is not None:
        pred = iso_forest_model.predict([_extract_features(log)])[0]
        if pred == -1:
            anomalies_detected.append("Multi-Dimensional Behavior Anomaly (Isolation Forest)")
            statistical_points += 40

    anomaly_score = min(100, statistical_points)

    # --- 3. Sensitivity Score ---
    sens_score_map = {'LOW': 25, 'MEDIUM': 50, 'HIGH': 75, 'CRITICAL': 100}
    sensitivity_score = sens_score_map.get(sensitivity, 25)

    # --- 4. Risk Scoring Engine ---
    final_risk_score = (0.40 * rule_score) + (0.40 * anomaly_score) + (0.20 * sensitivity_score)
    final_risk_score = round(max(0.0, min(100.0, final_risk_score)), 1)

    if final_risk_score >= 76:
        severity = 'CRITICAL'
    elif final_risk_score >= 51:
        severity = 'HIGH'
    elif final_risk_score >= 26:
        severity = 'MEDIUM'
    else:
        severity = 'LOW'

    # --- 5. AI Investigation Narrative ---
    narrative = generate_ai_narrative(
        username=username,
        role=u_info.get('role', 'User'),
        department=department,
        rowcount=rowcount,
        sensitivity=sensitivity,
        data_asset=data_asset,
        timestamp=timestamp,
        rules_violated=rules_violated,
        anomalies_detected=anomalies_detected,
        destination=destination,
        avg_rowcount=avg_rowcount,
        typical_hours=typical_hours,
        risk_score=final_risk_score,
        severity=severity
    )

    return {
        'timestamp': timestamp,
        'user_id': user_id,
        'username': username,
        'department': department,
        'data_asset': data_asset,
        'data_sensitivity': sensitivity,
        'query_type': query_type,
        'rowcount': rowcount,
        'access_method': log['access_method'],
        'destination': destination,
        'risk_score': final_risk_score,
        'severity': severity,
        'rules_violated': rules_violated,
        'anomalies_detected': anomalies_detected,
        'ai_narrative': narrative,
        'status': 'OPEN'
    }


def generate_ai_narrative(username, role, department, rowcount, sensitivity, data_asset, timestamp,
                          rules_violated, anomalies_detected, destination, avg_rowcount, typical_hours,
                          risk_score, severity):
    """Generates a natural-sounding narrative report explaining the suspicious behavior."""
    time_str = timestamp.split(' ')[1] if ' ' in timestamp else timestamp
    hour_list_str = ", ".join(f"{h:02d}:00" for h in sorted(typical_hours)) if typical_hours else "Standard Business Hours"
    vol_mult = rowcount / avg_rowcount if avg_rowcount > 0 else 1.0

    narrative = (
        f"User {username} (Role: {role}, Dept: {department}) accessed the data asset '{data_asset}' "
        f"(Sensitivity: {sensitivity}) at {time_str} via a database query, retrieving {rowcount:,} records "
        f"and exporting to '{destination}'."
    )

    anom_details = []
    if "Off-hours Access" in rules_violated:
        anom_details.append(f"occurred outside their normal access window ({hour_list_str})")
    if vol_mult > 3.0:
        anom_details.append(f"exceeded their average query volume ({avg_rowcount:,.0f} records) by {vol_mult:.1f}x")
    if "USB Destination" in rules_violated:
        anom_details.append("targeted a local USB/removable media storage device, posing exfiltration risk")
    elif "External Email Destination" in rules_violated:
        anom_details.append(f"targeted an external public email address ({destination})")
    if "Cross-Department Access" in rules_violated:
        anom_details.append("accessed a data asset belonging to another department domain")
    if "First-Time Sensitive Access" in rules_violated:
        anom_details.append("involved their first documented interaction with this highly sensitive asset")

    if anom_details:
        narrative += " This action " + " and ".join(anom_details) + "."
    else:
        narrative += " This action conformed mostly to structural patterns but triggered minor alert thresholds."

    recs = {
        'CRITICAL': "immediate account containment, locking credentials, and network isolation",
        'HIGH': "escalation to the security response team for active forensic review",
        'MEDIUM': "scheduling a supervisor review and placing the user under active monitoring",
        'LOW': "continued automated surveillance"
    }

    narrative += f" Consequently, the system generated a {severity} risk profile (Score: {risk_score}/100) and recommends {recs.get(severity, 'continued observation')}."
    return narrative
