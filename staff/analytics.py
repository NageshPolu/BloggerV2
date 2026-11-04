"""Optional verified Google Analytics 4 and AdSense reporting.

Uses a dedicated refresh token with read-only scopes. No guessed property/account IDs,
no inferred revenue, and no secrets in output. If credentials are absent, unavailable
is explicitly reported. Requires separately authorized GA4/AdSense API access.
"""
import json
import os
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

OUTPUT = Path(__file__).resolve().parent / 'analytics.json'

def post_json(url, payload, token):
    request = urllib.request.Request(url, data=json.dumps(payload).encode(),
        headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.load(response)

def get_json(url, token):
    request = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + token})
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.load(response)

def token_for_reporting():
    keys = ('GOOGLE_REPORTING_CLIENT_ID', 'GOOGLE_REPORTING_CLIENT_SECRET',
            'GOOGLE_REPORTING_REFRESH_TOKEN')
    if not all(os.getenv(key) for key in keys):
        return None
    data = urllib.parse.urlencode({
        'client_id': os.environ[keys[0]], 'client_secret': os.environ[keys[1]],
        'refresh_token': os.environ[keys[2]], 'grant_type': 'refresh_token'}).encode()
    request = urllib.request.Request('https://oauth2.googleapis.com/token', data=data)
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.load(response)['access_token']

def collect():
    result = {'traffic': {'status': 'not_connected'},
              'adsense': {'status': 'not_connected'}}
    token = token_for_reporting()
    if not token:
        return result
    property_id = os.getenv('GA4_PROPERTY_ID', '').strip()
    account = os.getenv('ADSENSE_ACCOUNT_ID', '').strip()
    if property_id.isdigit():
        try:
            data = post_json('https://analyticsdata.googleapis.com/v1beta/properties/' +
                property_id + ':runReport', {
                    'dateRanges': [{'startDate': '7daysAgo', 'endDate': 'yesterday'}],
                    'metrics': [{'name': 'sessions'}, {'name': 'totalUsers'},
                                {'name': 'screenPageViews'}]}, token)
            rows = data.get('rows') or []
            values = rows[0].get('metricValues', []) if rows else []
            if len(values) == 3:
                result['traffic'] = {'status': 'verified', 'period': 'last 7 completed days',
                    'sessions': int(values[0]['value']), 'users': int(values[1]['value']),
                    'pageviews': int(values[2]['value']), 'source': 'GA4 Data API'}
            else:
                result['traffic'] = {'status': 'no_data'}
        except Exception as exc:
            result['traffic'] = {'status': 'error', 'reason': type(exc).__name__}
    if account.startswith('accounts/') and '/' not in account[len('accounts/'):]:
        try:
            end = date.today() - timedelta(days=1)
            start = end - timedelta(days=6)
            query = urllib.parse.urlencode({'dateRange': 'CUSTOM',
                'startDate.year': start.year, 'startDate.month': start.month,
                'startDate.day': start.day, 'endDate.year': end.year,
                'endDate.month': end.month, 'endDate.day': end.day,
                'metrics': ['ESTIMATED_EARNINGS', 'IMPRESSIONS'],
                'dimensions': ['DATE']}, doseq=True)
            data = get_json('https://adsense.googleapis.com/v2/' + account +
                            '/reports:generate?' + query, token)
            headers = [h.get('name') for h in data.get('headers', [])]
            earnings_index = headers.index('ESTIMATED_EARNINGS')
            impression_index = headers.index('IMPRESSIONS')
            earnings = sum(float(row['cells'][earnings_index]['value'])
                           for row in data.get('rows', []))
            impressions = sum(int(float(row['cells'][impression_index]['value']))
                              for row in data.get('rows', []))
            result['adsense'] = {'status': 'verified', 'period': 'last 7 completed days',
                'estimated_earnings': round(earnings, 2),
                'impressions': impressions,
                'currency': data.get('metadata', {}).get('currencyCode', 'unknown'),
                'source': 'AdSense Management API v2'}
        except Exception as exc:
            result['adsense'] = {'status': 'error', 'reason': type(exc).__name__}
    return result

if __name__ == '__main__':
    OUTPUT.write_text(json.dumps(collect(), indent=2) + '\n')
