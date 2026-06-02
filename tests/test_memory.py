import json
import unittest

from swarm.config import SwarmConfig
from swarm.memory import Event, SharedMemory


class TestSharedMemory(unittest.TestCase):
    def test_create_root_and_add_children_build_tree_and_events(self):
        memory = SharedMemory()

        root = memory.create_root("build a calculator")
        children = memory.add_children(root.node_id, ["parse input", "evaluate expression"])

        self.assertEqual(root.node_id, "0")
        self.assertEqual(root.children_ids, ["0.0", "0.1"])
        self.assertEqual([child.parent_id for child in children], ["0", "0"])
        self.assertEqual([event.event_type for event in memory.events], ["create", "split"])

    def test_get_context_for_node_includes_path_and_sibling_solution(self):
        memory = SharedMemory(config=SwarmConfig(max_context_chars=1000))
        memory.create_root("root task")
        memory.add_children("0", ["first child", "second child"])
        memory.get_node("0.0").solution = "first solution"
        memory.get_node("0.0").status = "done"

        context = memory.get_context_for_node("0.1")

        self.assertIn("=== 任务分解路径 ===", context)
        self.assertIn("[0] root task", context)
        self.assertIn("[0.1] second child", context)
        self.assertIn("=== 同级已完成 ===", context)
        self.assertIn("first solution", context)

    def test_context_respects_tiny_budget_by_omitting_sibling_section(self):
        memory = SharedMemory(config=SwarmConfig(max_context_chars=20))
        memory.create_root("root task")
        memory.add_children("0", ["first child", "second child"])
        memory.get_node("0.0").solution = "first solution"

        context = memory.get_context_for_node("0.1")

        self.assertIn("=== 任务分解路径 ===", context)
        self.assertNotIn("=== 同级已完成 ===", context)

    def test_save_and_load_round_trip_nodes(self):
        memory = SharedMemory()
        memory.create_root("root")
        memory.add_children("0", ["child"])

        with self.subTest("save JSON shape"):
            import tempfile

            with tempfile.TemporaryDirectory() as tmp:
                path = f"{tmp}/state.json"
                memory.save(path)

                with open(path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                self.assertEqual(set(raw), {"nodes", "events"})

                loaded = SharedMemory.load(path)
                self.assertEqual(loaded.get_node("0").task, "root")
                self.assertEqual(loaded.get_node("0.0").parent_id, "0")

    def test_event_to_dict_uses_compact_keys(self):
        event = Event(timestamp="2026-06-02T00:00:00", node_id="0.1", event_type="solve", detail="done")

        self.assertEqual(event.to_dict(), {"ts": "2026-06-02T00:00:00", "node": "0.1", "type": "solve", "detail": "done"})


if __name__ == "__main__":
    unittest.main()
