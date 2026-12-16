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

    def test_outage(self):
        state=dict(events=[],active={},count={})
        for label in ("服务器","数据库","磁盘","COS","HTTPS","任务进程"):
            for flag in [True,False,True,True,True,False,False]:
                watch.transition(state,label,flag)
        self.assertEqual([e["topic"] for e in state["events"]],["alert","recovery"]*6)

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
