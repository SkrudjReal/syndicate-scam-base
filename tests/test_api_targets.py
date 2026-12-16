import ast
import unittest
from pathlib import Path
from typing import Optional
from unittest.mock import AsyncMock
try:
    from fastapi import FastAPI, Depends, Header, HTTPException, Query
    from fastapi.testclient import TestClient
    from pydantic import BaseModel
except ImportError:
    FastAPI = None


@unittest.skipIf(FastAPI is None, 'API test requires FastAPI and httpx')
class ApiTargetTests(unittest.TestCase):
    def setUp(self):
        import re
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'api/api.py').read_text())
        names = {'verify_api_key', '_normalize_link', 'check_scam_api', 'ScamCheckResponse', 'ScamCheckErrorResponse'}
        nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name in names]
        async def repo_dependency():
            return self.repo
        self.repo = AsyncMock()
        self.repo.get_user.return_value = {'id': 777000, 'full_name': 'Example', 'username': 'example_user'}
        self.repo.get_check_status.return_value = {'scam_id': 777000, 'scam_reason': 'Example reason'}
        self.repo.get_scamdb_admin.return_value = None
        self.repo.get_admin_staff.return_value = None
        app = FastAPI()
        ns = dict(app=app, re=re, Optional=Optional, Query=Query, BaseModel=BaseModel,
                  Depends=Depends, HTTPException=HTTPException, Header=Header,
                  API_KEY='test-key', get_repo_users=repo_dependency)
        exec(compile(ast.Module(body=nodes, type_ignores=[]), '<api-target-tests>', 'exec'), ns)
        self.client = TestClient(app)

    def test_both_parameters_accept_ids_and_usernames(self):
        for param in ('link', 'user_id'):
            for value, normalized in [('777000', 777000), ('example_user', 'example_user'),
                                      ('@Example_User', 'example_user'), (' 777000 ', 777000),
                                      ('-1001234567890', -1001234567890)]:
                with self.subTest(param=param, value=value):
                    result = self.client.get('/api/scam/check', params={param: value}, headers={'X-API-Key': 'test-key'})
                    self.assertEqual(result.status_code, 200, result.text)
                    self.repo.get_user.assert_awaited_with(normalized)
                    self.assertEqual(result.json()['status'], 'scam')

    def test_unknown_remains_404(self):
        self.repo.get_user.return_value = None
        response = self.client.get('/api/scam/check', params={'user_id': '@example_user'}, headers={'X-API-Key': 'test-key'})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()['detail'], 'User not found in database')

    def test_bad_input_and_conflicting_aliases_are_rejected(self):
        for params in [{}, {'link': ' '}, {'link': 'abc?x'}, {'link': str(2**64)},
                       {'link': '777000', 'user_id': 'example_user'}]:
            self.repo.get_user.reset_mock()
            response = self.client.get('/api/scam/check', params=params, headers={'X-API-Key': 'test-key'})
            self.assertEqual(response.status_code, 422)
            self.repo.get_user.assert_not_awaited()

    def test_auth_is_still_required(self):
        response = self.client.get('/api/scam/check', params={'link': '777000'})
        self.assertEqual(response.status_code, 401)
        self.repo.get_user.assert_not_awaited()
