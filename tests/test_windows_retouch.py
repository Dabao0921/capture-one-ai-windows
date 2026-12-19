"""Face Skin contract and registration guards. Does not start Capture One."""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

from c1ai.contracts import Refused, validate_structured_patch
from c1ai.native_modules import adjust_retouch, retouch_matches
from c1ai.windows_backend import NativeError, WindowsBackend


class FaceSkinTest(unittest.TestCase):
    def test_absolute_values(self):
        for patch in ({"even_skin": 0}, {"blemish_removal": 100}, {"even_skin": 12.5, "blemish_removal": 22}):
            self.assertEqual(validate_structured_patch({"module": "retouch", "patch": patch}), patch)

    def test_invalid_patch(self):
        for patch in ({}, {"even_skin": True}, {"blemish_removal": "5"}, {"even_skin": -1},
                      {"even_skin": None}, {"even_skin": 101}, {"even_skin": float("nan")},
                      {"even_skin": float("inf")}, {"include_neck": True}, {"action": "reset"}):
            with self.subTest(patch=patch), self.assertRaises(Refused):
                validate_structured_patch({"module": "retouch", "patch": patch})

    def test_only_bound_copy_background(self):
        with tempfile.TemporaryDirectory() as root:
            b = WindowsBackend.__new__(WindowsBackend)
            b.state_dir = Path(root)
            b.config = json.loads((Path(__file__).parents[1]/"config/native-profile-16.9.2.json").read_text())
            b.copy_actions = b.config['copy_actions']
            source = {"document": {"path": "test.cocatalogdb"}, "image": {"path": "test.arw"}}
            t = dict(source, variant={"id": "photo"}, instance={"version": "16.9.2.3976"}, layer="Background")
            obs = {"target": t, "session_binding": {"uuid": "album"}}
            def writable():
                return b.capabilities_for(obs)["modules"]["retouch"]["writable"]
            self.assertFalse(writable())
            for mode, session, allowed in (("original", "album", False), ("copy", "other", False),
                                           (None, "album", False), ("copy", "album", True)):
                entry = dict(source, session_uuid=session, edit_mode=mode)
                (Path(root)/"candidates.json").write_text(json.dumps({"photo": entry}))
                self.assertEqual(writable(), allowed)
            t["layer"] = {"native_id": "local"}
            self.assertFalse(writable())
            t["layer"] = "Background"
            t["instance"]["version"] = "other"
            self.assertFalse(writable())

    def test_missing_or_multiple_faces_do_not_dispatch(self):
        b = Mock()
        for count in (0, 2):
            with self.assertRaises(NativeError) as raised:
                adjust_retouch(b, {"even_skin": 15}, {"state": {"face_count": count}})
            self.assertEqual(raised.exception.code, "SINGLE_FACE_REQUIRED")
        b.action.assert_not_called()

    def test_verify_identity_masks_and_unchanged_values(self):
        old = dict(face_count=1, faces=[{"x": .4, "y": .3, "width": .12, "height": .15}],
                   impact=100, texture=0, values={"even_skin": 0, "blemish_removal": 0},
                   include_neck={"even_skin": True, "blemish_removal": True}, layers=[])
        actual = deepcopy(old)
        actual["values"]["even_skin"] = 25
        actual["include_neck"]["even_skin"] = False
        actual["layers"] = [dict(face_matches=True, overrides=[], masks={"even_skin": True, "blemish_removal": False})]
        patch = {"even_skin": 25}
        self.assertTrue(retouch_matches(old, actual, patch))
        for path, value in [(("faces", 0, "x"), .5), (("face_count",), 0),
                            (("impact",), 0), (("texture",), 4), (("layers",), []),
                            (("values", "blemish_removal"), 5), (("values", "even_skin"), 10),
                            (("layers", 0, "face_matches"), False), (("layers", 0, "overrides"), ["even_skin"]),
                            (("layers", 0, "masks", "even_skin"), False), (("include_neck", "even_skin"), True)]:
            bad = deepcopy(actual)
            node = bad
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            with self.subTest(path=path):
                self.assertFalse(retouch_matches(old, bad, patch))

    def test_detail_contract(self):
        from c1ai.contracts import fields_for, validate_patch
        self.assertNotIn("clarity", fields_for({}))
        self.assertEqual(fields_for({"module":"local_detail"}), ["clarity","structure"])
        meta = {"clarity":{"writable":True,"min":-100,"max":100,"precision":1}}
        for value in (-100, 0, 100):
            self.assertEqual(validate_patch({"module":"local_detail","patch":{"clarity":value}},meta), {"clarity":value})
        for value in (False, .1, 101, -101):
            with self.assertRaises(Refused):
                validate_patch({"module":"local_detail","patch":{"clarity":value}},meta)

    def test_heal_point_and_readback(self):
        from c1ai.native_modules import verify_mask_result
        arrow = {"source":{"x":120,"y":100}, "destination":{"x":100,"y":100}}
        patch = dict(action="heal_point",size=10,**arrow)
        validate_structured_patch({"module":"layers","patch":{"action":"create_heal"}})
        validate_structured_patch({"module":"masks","patch":patch})
        for bad in ({"source":arrow["destination"]},{"size":0},{"size":True},{"size":65},
                    {"source":{"x":-1,"y":2}},{"destination":{"x":float("nan"),"y":2}}):
            with self.assertRaises(Refused):
                validate_structured_patch({"module":"masks","patch":{**patch,**bad}})
        old = dict(applicable=True,buffered=False,repair="Heal",arrows=[])
        new = dict(old,arrows=[arrow])
        verify_mask_result(patch,old,new)
        for bad in (old,dict(new,buffered=True),dict(new,repair="Clone"),
                    dict(new,arrows=[dict(arrow,source={"x":123,"y":100})])):
            with self.assertRaises(NativeError):
                verify_mask_result(patch,old,bad)
