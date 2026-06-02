import unittest

from swarm.contracts import MergeResult, SolveResult, SplitResult, SubTaskSpec


class TestContracts(unittest.TestCase):
    def test_sub_task_spec_to_prompt_includes_optional_io(self):
        spec = SubTaskSpec(
            name="parse",
            description="Parse input",
            inputs="raw text",
            outputs="tokens",
        )

        self.assertEqual(spec.to_prompt(), "Parse input\n输入: raw text\n输出: tokens")

    def test_split_result_from_dict_accepts_string_and_dict_subtasks(self):
        result = SplitResult.from_dict(
            {
                "atomic": False,
                "reason": "needs parts",
                "sub_tasks": [
                    "implement parser",
                    {"description": "merge outputs", "input": "parts", "output": "program"},
                ],
            }
        )

        self.assertFalse(result.atomic)
        self.assertEqual([task.description for task in result.sub_tasks], ["implement parser", "merge outputs"])
        self.assertEqual(result.sub_tasks[1].inputs, "parts")
        self.assertEqual(result.sub_tasks[1].outputs, "program")

    def test_split_result_from_dict_forces_invalid_non_atomic_to_atomic(self):
        result = SplitResult.from_dict({"atomic": False, "sub_tasks": ["only one"]})

        self.assertTrue(result.atomic)
        self.assertIn("子任务数=1", result.reason)

    def test_solve_result_validate_rejects_empty_or_non_code_output(self):
        empty = SolveResult(code="  \n").validate()
        prose = SolveResult(code="just a sentence").validate()

        self.assertFalse(empty.success)
        self.assertEqual(empty.error, "生成的代码为空")
        self.assertFalse(prose.success)
        self.assertEqual(prose.error, "输出不像有效的 Python 代码")

    def test_solve_result_validate_accepts_python_like_output(self):
        result = SolveResult(code="def answer():\n    return 42").validate()

        self.assertTrue(result.success)
        self.assertEqual(result.error, "")

    def test_merge_result_validate_marks_empty_and_counts_components(self):
        result = MergeResult(code="").validate(expected_components=3)

        self.assertFalse(result.success)
        self.assertEqual(result.components_used, 3)
        self.assertEqual(result.error, "合并结果为空")


if __name__ == "__main__":
    unittest.main()
