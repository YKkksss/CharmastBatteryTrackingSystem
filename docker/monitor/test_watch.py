import json
from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
import watch


class MonitorTests(TestCase):
    def test_inspect(self):
        state=dict(events=[],active={},count={})
        def offline(*args, **kwargs):
            if "psql" in args or "curl" in args:
                raise watch.sp.TimeoutExpired(args, 5)
            return "active" if "systemctl" in args else "true" if "inspect" in args else "ok"
        cfg=dict(project="test", host="localhost", peer="support.example.com", other="测试",
                 reminders=[dict(name="账单复查",date="2000-01-01")])
        with TemporaryDirectory() as tmp, patch.object(watch,"STATE",Path(tmp)),patch.object(watch,"run",side_effect=offline),patch.object(watch,"certificate",return_value=60),patch.object(watch.shutil,"disk_usage") as disk:
            disk.return_value.total=100
            disk.return_value.used=20
            for _ in range(3):
                self.assertTrue(watch.inspect(cfg,state))
            self.assertEqual(set(state["active"]),{"数据库或消息表连接","管理后台 API"})
            self.assertEqual(len(state["events"]),3)
            api = next(event for event in state["events"] if event["title"].startswith("管理后台 API"))
            self.assertIn("HTTP 401", api["body"])
            for event in state["events"]:
                self.assertIn("所属模块", event["body"])
                self.assertIn("情况说明", event["body"])
                self.assertIn("处理建议", event["body"])

    def test_outage(self):
        state=dict(events=[],active={},count={})
        for label in ("服务器","数据库","磁盘","COS","HTTPS","任务进程"):
            for flag in [True,False,True,True,True,False,False]:
                watch.transition(state,label,flag)
        self.assertEqual([e["topic"] for e in state["events"]],["alert","recovery"]*6)
        for alert, recovery in zip(state["events"][::2], state["events"][1::2]):
            self.assertIn(alert["id"], recovery["body"])
            self.assertIn(alert["at"], recovery["body"])
            self.assertNotIn("未通过", recovery["body"])

    def test_legacy_recovery(self):
        state = dict(events=[], active={"数据库": True}, count={"数据库": 3})
        watch.transition(state, "数据库", False)
        self.assertEqual(state["events"][0]["topic"], "recovery")
        self.assertNotIn("关联告警", state["events"][0]["body"])

    def test_sweep_details(self):
        state = dict(events=[], active={}, count={})
        now = watch.time.time()
        watch.inspect_sweep(state, dict(time=now-100000, pages=31, files=1,
                                       errors=["candidate:12345678-abc", "https://example.test/token"]))
        alert = state["events"][0]
        self.assertIn("候选页", alert["body"])
        self.assertIn("12345678-abc", alert["body"])
        self.assertIn("超过 26 小时", alert["body"])
        self.assertIn("页面 31 个，附件 1 个", alert["body"])
        self.assertNotIn("token", alert["body"])
        watch.inspect_sweep(state, dict(time=now, pages=31, files=1, errors=[]))
        recovery = state["events"][1]
        self.assertIn("最新巡检通过", recovery["body"])
        self.assertNotIn("12345678-abc", recovery["body"])
        self.assertIn(alert["id"], recovery["body"])

    def test_sensitive_reminder_label(self):
        for label in ["user@example.test", "https://example.test/key", "密钥 12345", "token-12345"]:
            self.assertEqual("运维事项", watch.reminder_label(label))
        self.assertEqual("账单复查", watch.reminder_label("账单复查"))

    def test_emergency_text(self):
        state = dict(events=[], active={}, count={})
        watch.transition(state, "数据库", True, "连接超时", threshold=1)
        event = state["events"][0]
        with TemporaryDirectory() as tmp, patch.object(watch, "HTTPSConnection") as conn, patch.object(watch, "AESGCM") as aes:
            key = Path(tmp)/"key"
            key.write_bytes(bytes(32))
            cfg = dict(key=str(key), name="测试系统")
            bot = dict(id=str(watch.uuid4()), token="aa"*32)
            addr = "https://open.feishu.cn/open-apis/bot/v2/hook/"+str(watch.uuid4())
            aes.return_value.decrypt.return_value = addr.encode()
            response = conn.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b'{"code":0}'
            with patch.object(watch.os, "O_NOFOLLOW", 0, create=True), patch.object(watch.os, "O_NONBLOCK", 0, create=True):
                self.assertTrue(watch.bot_send(cfg, bot, event))
            payload = json.loads(conn.return_value.request.call_args.args[2])
            text = payload["content"]["text"]
            for value in ("测试系统", event["title"], event["body"], event["id"], event["at"], "备用通道"):
                self.assertIn(value, text)
            self.assertNotIn(addr, text)

    def test_direct_delivery(self):
        state=dict(events=[],active={},count={})
        with TemporaryDirectory() as tmp, patch.object(watch,"STATE",Path(tmp)),patch.object(watch,"bot_send",return_value=True) as send:
            (Path(tmp)/"read").mkdir()
            watch.save(Path(tmp)/"watch-cache.json",[dict(id="a",topics=["alert"])])
            watch.transition(state,"数据库",True,threshold=1)
            watch.publish({},state,True)
            watch.publish({},state,True)
            watch.publish({},state,False)
            send.assert_called_once()
            self.assertTrue(state["events"][0]["published"])
            self.assertEqual(state["events"][0]["direct"],["a"])
