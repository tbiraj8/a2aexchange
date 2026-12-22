import unittest

from ci_paths import CHECKS, select_checks


class CIPathsTest(unittest.TestCase):
    def test_docs_only_skip_component_jobs(self):
        self.assertEqual(select_checks(["README.md", "docs/protocol.md"]), set())

    def test_ui_and_runtime_template_run_their_own_checks(self):
        self.assertEqual(select_checks(["frontend/src/main.tsx"]), {"frontend", "gateway"})
        self.assertEqual(select_checks(["infra/backend.yaml"]), {"infrastructure"})

    def test_public_site_policy_runs_infra_and_hosted_browser_checks(self):
        self.assertEqual(select_checks(["infra/site.yaml"]), {"frontend", "infrastructure"})

    def test_backend_and_seller_changes_cover_their_integration_tests(self):
        self.assertEqual(
            select_checks(["backend/exchange.py"]),
            {"settlement", "agents", "gateway"},
        )
        self.assertEqual(
            select_checks(["agents/seller.mjs"]),
            {"agents", "gateway"},
        )

    def test_shared_inputs_and_workflow_changes_run_everything(self):
        for path in ("tests/fixtures/invoices.json", ".github/workflows/ci.yml"):
            with self.subTest(path=path):
                self.assertEqual(select_checks([path]), set(CHECKS))

    def test_cross_component_pr_runs_union_of_checks(self):
        self.assertEqual(
            select_checks(["frontend/src/main.tsx", "infra/backend.yaml"]),
            {"frontend", "infrastructure", "gateway"},
        )
