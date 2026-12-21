"""Offline owner-login tests, using disposable settings only."""
import json
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import settings


class LoginTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.owner=settings.Settings(self.path)
        self.password=secrets.token_hex(14)
        self.form=dict(mode="password",password=self.password,confirm=self.password,ack=True)
        self.owner.post("/pair",{},"")
        self.token=self.owner.post("/unlock",dict(code=self.owner.code()),"")["token"]

    def test_password_round_trip(self):
        self.assertEqual(self.owner.mode,"pin")
        self.owner.sessions.add("second")
        self.owner.post("/pair",{},"")
        token=self.owner.post("/access",self.form,self.token)["token"]
        self.assertFalse(self.owner.code())
        self.assertEqual(self.owner.sessions,{token})
        self.assertNotIn(self.password,(self.path/"login.json").read_text())
        with self.assertRaises(PermissionError):
            self.owner.post("/settings",{},self.token)
        again=settings.Settings(self.path)
        self.assertEqual(again.post("/login-mode",{},""),{"mode":"password"})
        with self.assertRaises(settings.LoginError):
            again.post("/pair",{},"")
        with self.assertRaises(settings.LoginError):
            again.post("/unlock",dict(code="000000"),"")
        fresh=again.post("/unlock",dict(password=self.password),"")["token"]
        body=json.dumps(again.post("/settings",{},fresh))
        for private in [self.password,again.digest.hex(),again.salt.hex()]:
            self.assertNotIn(private,body)
        again.post("/logout",{},fresh)
        with self.assertRaises(PermissionError):
            again.post("/settings",{},fresh)

    def test_access_validation(self):
        with self.assertRaises(PermissionError):
            self.owner.post("/access",self.form,"")
        for change in [dict(password="short",confirm="short"),dict(ack=False),dict(confirm="different"),dict(mode="other")]:
            with self.assertRaises(settings.LoginError):
                self.owner.post("/access",dict(self.form,**change),self.token)
        self.assertEqual(self.owner.mode,"pin")
        self.assertFalse((self.path/"login.json").exists())

    def test_rotate_and_restore(self):
        token=self.owner.post("/access",self.form,self.token)["token"]
        with self.assertRaises(settings.LoginError):
            self.owner.post("/access",dict(mode="pin",current="wrong"),token)
        nextpw=secrets.token_hex(14)
        updated=dict(self.form,current=self.password,password=nextpw,confirm=nextpw)
        token=self.owner.post("/access",updated,token)["token"]
        with self.assertRaises(settings.LoginError):
            self.owner.post("/unlock",dict(password=self.password),"")
        self.owner.post("/access",dict(mode="pin",current=nextpw),token)
        restored=settings.Settings(self.path)
        restored.post("/pair",{},"")
        self.assertTrue(restored.code())
        self.assertEqual(json.loads((self.path/"login.json").read_text()),{"mode":"pin"})

    def test_bad_record_and_write_failure(self):
        with patch("settings.atomic",side_effect=OSError):
            with self.assertRaises(OSError):
                self.owner.post("/access",self.form,self.token)
        self.assertEqual(self.owner.mode,"pin")
        self.assertIn(self.token,self.owner.sessions)
        (self.path/"login.json").write_text("{")
        other=settings.Settings(self.path)
        self.assertEqual(other.mode,"locked")
        with self.assertRaises(settings.LoginError):
            other.post("/pair",{},"")

    def test_cooldown(self):
        with patch("settings.password_key",side_effect=lambda p,s:p.encode()),patch("settings.time.monotonic",return_value=100):
            self.owner.post("/access",self.form,self.token)
            for _ in range(5):
                with self.assertRaises(settings.LoginError):
                    self.owner.post("/unlock",{"password":"incorrect"},"")
            with self.assertRaises(settings.LoginError):
                self.owner.post("/unlock",self.form,"")
            with patch("settings.time.monotonic",return_value=161):
                self.assertTrue(self.owner.post("/unlock",self.form,"")["token"])
