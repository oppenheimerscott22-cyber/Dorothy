"""Offline checks. Do not require ComfyUI, weights, GPU or FFmpeg on the test host."""
from pathlib import Path
import unittest
from unittest.mock import patch

import film


class FilmTests(unittest.TestCase):
    tag = "4"*32
    job = "a"*32

    def test_no_remote_or_media_inputs(self):
        prompt="落叶压低水面，倒影碎开。"
        graph=film.workflow(prompt,self.tag,7)
        self.assertEqual(graph["6"]["inputs"]["prompt"], prompt)
        self.assertEqual(graph["6"]["inputs"]["clip"],["3",0])
        self.assertEqual(graph["3"]["class_type"],"CLIPLoader")
        self.assertEqual(graph["15"]["inputs"]["filename_prefix"],"Dorothy/"+self.tag)
        self.assertFalse(any("audio" in str(n).lower() or "http" in str(n) for n in graph.values()))
        with self.assertRaises(film.Busy):
            film.workflow(prompt,"../invalid",1)

    def test_render_gate_and_revoke(self):
        empty={"queue_running":[],"queue_pending":[]}
        stats={"devices":[{"vram_free":9*2**30,"type":"cuda"}]}
        with (patch.object(film.render_policy,"load",return_value=film.render_policy.Policy()),
              patch.object(film,"api",side_effect=[stats,empty,empty,empty]) as api,
              patch.object(film,"tools",return_value={}),patch.object(film,"check_models"),
              patch.object(film,"memory",return_value=(10,18))):
            with self.assertRaisesRegex(film.Busy,"可提交内存"):
                film.ready(Path.cwd(),{})
            with self.assertRaises(film.Busy):
                film.submit("test",self.tag,lambda:False)
            self.assertEqual(api.call_count,3)

    def test_only_own_completed_output(self):
        def entry(folder="Dorothy", name=None):
            return {self.job:{"status":{"completed":True,"status_str":"success"},
                "outputs":{"15":{"images":[{"type":"output","subfolder":folder,
                    "filename":name or self.tag+"_00001_.mp4"}]}}}}
        with patch.object(film,"api",return_value={}) as api:
            self.assertIsNone(film.output(self.job,self.tag,lambda:True))
            for response in [entry("video"), entry(name="unrelated.mp4"), entry(name="../"+self.tag+"_01.mp4")]:
                api.reset_mock()
                api.return_value=response
                with self.assertRaises(film.Busy):
                    film.output(self.job,self.tag,lambda:True)
                api.assert_called_once()
            raw=b"\0\0\0 ftypTEST"
            api.side_effect=[entry(),raw]
            self.assertEqual(film.output(self.job,self.tag,lambda:True),raw)
            self.assertTrue(api.call_args.args[0].startswith("/view?filename="+self.tag))
            api.reset_mock()
            with self.assertRaises(film.Busy):
                film.output(self.job,self.tag,lambda:False)
            api.assert_not_called()
