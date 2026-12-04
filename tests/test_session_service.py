"""Service workflow tests without a database or filesystem."""
import unittest
import uuid
from contextlib import contextmanager
from unittest.mock import Mock

from domain import Problem
from services import CollectionService


class SessionServiceTests(unittest.TestCase):
    def setUp(self):
        self.dao = Mock()
        self.service = CollectionService.__new__(CollectionService)
        self.service.session_dao = self.dao
        self.connection = object()
        self.committed = False
        self.rolled_back = False
        @contextmanager
        def transaction():
            try:
                yield self.connection
            except Exception:
                self.rolled_back = True
                raise
            else:
                self.committed = True
        self.service.write = transaction
        self.item_id = str(uuid.uuid4())
        self.payload = {"item_id": self.item_id, "occurred_on": "2026-12-04"}
        self.dao.find_active_item.return_value = {"id": self.item_id, "status": "not_started"}

    def test_first_session_starts_item_in_same_transaction(self):
        result = self.service.create_session(self.payload)
        uuid.UUID(result["id"])
        self.dao.insert.assert_called_once()
        self.assertIs(self.dao.insert.call_args.args[0], self.connection)
        self.assertEqual(self.dao.update_item_status.call_args.args[:3],
                         (self.connection, self.item_id, "in_progress"))
        self.assertTrue(self.committed)

    def test_later_session_does_not_reopen_finished_item(self):
        self.dao.find_active_item.return_value["status"] = "completed"
        self.service.create_session(self.payload)
        self.dao.update_item_status.assert_not_called()
        self.assertTrue(self.committed)

    def test_explicit_status_is_applied(self):
        self.service.create_session(dict(self.payload, status="completed"))
        self.assertEqual(self.dao.update_item_status.call_args.args[2], "completed")

    def test_missing_item_does_not_insert(self):
        self.dao.find_active_item.return_value = None
        with self.assertRaises(Problem) as failure:
            self.service.create_session(self.payload)
        self.assertEqual(failure.exception.status, 404)
        self.dao.insert.assert_not_called()
        self.assertTrue(self.rolled_back)

    def test_insert_failure_rolls_back_without_updating_status(self):
        self.dao.insert.side_effect = RuntimeError("write failed")
        with self.assertRaises(RuntimeError):
            self.service.create_session(self.payload)
        self.dao.update_item_status.assert_not_called()
        self.assertTrue(self.rolled_back)

    def test_invalid_input_never_reaches_dao(self):
        for change in ({"status": []}, {"status": {"bad": True}}, {"item_id": "invalid"},
                       {"occurred_on": "2026-02-30"}, {"amount": -1}):
            with self.subTest(change=change):
                with self.assertRaises(Problem):
                    self.service.create_session(dict(self.payload, **change))
        self.dao.insert.assert_not_called()
