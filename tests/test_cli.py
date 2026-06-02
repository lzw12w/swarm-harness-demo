import argparse
import os
import tempfile
import unittest
from unittest.mock import patch

import cli


class TestCliHelpers(unittest.TestCase):
    def test_get_agent_kwargs_maps_model_endpoint_and_key(self):
        args = argparse.Namespace(model="m", base_url="http://localhost", api_key="secret")

        self.assertEqual(
            cli.get_agent_kwargs(args),
            {"model": "m", "base_url": "http://localhost", "api_key": "secret"},
        )

    def test_get_config_filters_none_and_sets_verbose_and_persistence(self):
        args = argparse.Namespace(
            max_depth=3,
            max_concurrent=None,
            max_retries=4,
            timeout=None,
            state_file="state.json",
            quiet=True,
        )

        config = cli.get_config(args)

        self.assertEqual(config.max_depth, 3)
        self.assertEqual(config.max_retries, 4)
        self.assertEqual(config.persist_path, "state.json")
        self.assertFalse(config.verbose)
        self.assertTrue(config.persist_to_file)

    def test_read_task_prefers_file_over_inline_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "task.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write(" from file \n")

            result = cli.read_task(argparse.Namespace(file=path, task="inline"))

            self.assertEqual(result, "from file")

    def test_read_task_returns_inline_task_or_exits_when_missing(self):
        self.assertEqual(cli.read_task(argparse.Namespace(file=None, task="inline")), "inline")

        with self.assertRaises(SystemExit) as exc:
            cli.read_task(argparse.Namespace(file=None, task=None))
        self.assertEqual(exc.exception.code, 1)

    def test_build_parser_defaults_and_run_arguments(self):
        parser = cli.build_parser()

        args = parser.parse_args(["run", "task", "--no-tools", "--max-depth", "2"])

        self.assertEqual(args.command, "run")
        self.assertEqual(args.task, "task")
        self.assertFalse(args.tools)
        self.assertEqual(args.max_depth, 2)

    def test_cmd_tree_exits_when_state_file_missing(self):
        with patch("os.path.exists", return_value=False):
            with self.assertRaises(SystemExit) as exc:
                cli.cmd_tree(argparse.Namespace(state_file="missing.json", detail=False))

        self.assertEqual(exc.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
