import json
import re
from pathlib import Path
from django.conf import settings
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

User = get_user_model()


class PostmanCollectionE2ETests(TestCase):
    """Replay every request in postman_collection.json end-to-end against Django API."""

    @classmethod
    def setUpTestData(cls):
        call_command('seed_initial_data', verbosity=0)
        call_command('seed_demo_data', verbosity=0)
        cls.users = {
            'token_direktur': User.objects.get(username='direktur'),
            'token_admin': User.objects.get(username='admin'),
            'token_gudang': User.objects.get(username='gudang'),
            'token_stakeholder': User.objects.get(username='stakeholder'),
        }

    def _substitute(self, text, env):
        if not isinstance(text, str):
            return text
        return re.sub(r'\{\{(\w+)\}\}', lambda m: str(env.get(m.group(1), m.group(0))), text)

    def _flatten(self, items, prefix=''):
        out = []
        for it in items:
            if 'item' in it:
                out.extend(self._flatten(it['item'], prefix + it['name'] + ' > '))
            else:
                out.append((prefix + it['name'], it))
        return out

    def test_all_postman_requests_pass(self):
        collection_path = Path(settings.BASE_DIR) / 'postman_collection.json'
        collection = json.loads(collection_path.read_text(encoding='utf-8'))
        requests = self._flatten(collection.get('item', []))

        env = {'baseUrl': ''}
        failures = []

        for name, item in requests:
            req = item.get('request', {})
            method = req.get('method', 'GET').upper()
            url_obj = req.get('url', {})
            raw_url = url_obj.get('raw') if isinstance(url_obj, dict) else url_obj
            path = self._substitute(raw_url, env)

            client = APIClient()
            auth_val = ''
            for h in req.get('header', []):
                if h.get('key', '').lower() == 'authorization':
                    auth_val = h.get('value', '')

            m_tok = re.search(r'\{\{(token_\w+)\}\}', auth_val)
            if m_tok:
                client.force_authenticate(user=self.users[m_tok.group(1)])

            body_raw = req.get('body', {}).get('raw', '')
            payload = None
            if body_raw:
                substituted = self._substitute(body_raw, env)
                payload = json.loads(substituted)

            fn = getattr(client, method.lower())
            try:
                if payload is not None:
                    res = fn(path, data=payload, format='json')
                else:
                    res = fn(path)
                status_code = res.status_code
                try:
                    data = res.json()
                except Exception:
                    data = getattr(res, 'content', b'').decode('utf-8', errors='replace')[:200]
            except Exception as exc:
                status_code = 500
                data = f"EXCEPTION: {type(exc).__name__}: {exc}"

            # Extract env vars just like Postman test scripts
            results = data.get('results', data) if isinstance(data, dict) else data
            if 'List Customers' in name and isinstance(results, list) and results:
                env['customer_id'] = results[0]['id']
            elif 'List Suppliers' in name and isinstance(results, list) and results:
                env['supplier_id'] = results[0]['id']
            elif 'List Products (Direktur)' in name and isinstance(results, list) and results:
                env['product_id'] = results[0]['id']
            elif 'Chart of Accounts' in name and isinstance(results, list):
                for row in results:
                    if row.get('is_cash_bank') or row.get('account_code') in ('1110', '1120'):
                        env['cash_bank_id'] = row['id']
                        break
            elif 'Create Goods Receipt' in name and isinstance(data, dict) and 'id' in data:
                env['goods_receipt_id'] = data['id']
            elif 'Create Draft Sales Invoice' in name and isinstance(data, dict) and 'id' in data:
                env['invoice_id'] = data['id']
                if data.get('items'):
                    env['invoice_item_id'] = data['items'][0]['id']
            elif 'Create Delivery' in name and isinstance(data, dict) and 'id' in data:
                env['delivery_id'] = data['id']
                if data.get('items'):
                    env['delivery_item_id'] = data['items'][0]['id']
            elif 'List Employees' in name and isinstance(results, list) and results:
                env['employee_id'] = results[0]['id']
            elif 'Generate Monthly Payroll' in name and isinstance(data, dict):
                slips = data.get('results') or data.get('slips') or data.get('data')
                if isinstance(slips, list) and slips:
                    env['payroll_slip_id'] = slips[0]['id']
            elif 'List Accounting Periods' in name and isinstance(results, list) and results:
                env['period_id'] = results[0]['id']

            # Determine expected status
            if 'Should be 403' in name:
                expected = {403}
            elif 'Should be 401' in name:
                expected = {401}
            elif method == 'POST' and not any(k in path for k in ('/confirm/', '/approve/', '/close_period/')):
                expected = {201}
            else:
                expected = {200}

            if status_code not in expected:
                failures.append(f"[{status_code} != {expected}] {method} {name} ({path}) -> {str(data)[:220]}")

        if failures:
            self.fail(f"{len(failures)}/{len(requests)} Postman requests failed:\n" + "\n".join(failures))
