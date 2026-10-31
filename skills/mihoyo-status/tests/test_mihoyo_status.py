"""Unit and Integration Tests for mihoyo-status skill."""

import json
import os
import unittest
from unittest.mock import MagicMock, patch

from rich.console import Console

from scripts import auth, checkin
from scripts.client import GameRole
from scripts.config import (
    ACT_IDS,
    DS_SALT_BBS,
    DS_SALT_IOS,
    DS_SALT_WEB,
    MYS_DS_SALT,
    GameBiz,
)
from scripts.cookie_extractor import CookieExtractor
from scripts.crypto import (
    generate_ds_ios,
    generate_ds_v1,
    generate_ds_v2,
    generate_ds_v2_body,
    generate_ds_web,
    generate_hoyolab_ds_v2,
    generate_verify_ds,
)
from scripts.formatter import (
    format_seconds_to_time,
    render_checkin_results,
    render_role_status,
)


class TestCryptoAndDS(unittest.TestCase):
    def test_ds_v1_format(self):
        ds = generate_ds_v1()
        parts = ds.split(",")
        self.assertEqual(len(parts), 3)
        self.assertTrue(parts[0].isdigit())
        self.assertEqual(len(parts[1]), 6)
        self.assertEqual(len(parts[2]), 32)

    def test_ds_v2_format(self):
        url = "https://api-takumi-record.mihoyo.com/game_record/app/genshin/api/dailyNote?role_id=100000001&server=cn_gf01"
        ds = generate_ds_v2(url)
        parts = ds.split(",")
        self.assertEqual(len(parts), 3)
        self.assertTrue(parts[0].isdigit())
        self.assertEqual(len(parts[1]), 6)
        self.assertEqual(len(parts[2]), 32)

    def test_hoyolab_ds_v2(self):
        url = "https://bbs-api-os.hoyolab.com/game_record/app/hkrpg/api/note?role_id=800000001&server=prod_official_asia"
        ds = generate_hoyolab_ds_v2(url)
        parts = ds.split(",")
        self.assertEqual(len(parts), 3)

    def test_ds_ios_salt(self):
        """DS v1 iOS must use the confirmed mystool iOS salt."""
        ds = generate_ds_ios()
        parts = ds.split(",")
        self.assertEqual(len(parts), 3)
        # Recompute hash to ensure it matches the iOS salt, not the default.
        import hashlib

        t, r, h = parts
        expected = hashlib.md5(f"salt={DS_SALT_IOS}&t={t}&r={r}".encode()).hexdigest()
        self.assertEqual(h, expected)

    def test_ds_web_salt(self):
        ds = generate_ds_web()
        parts = ds.split(",")
        self.assertEqual(len(parts), 3)
        import hashlib

        t, r, h = parts
        expected = hashlib.md5(f"salt={DS_SALT_WEB}&t={t}&r={r}".encode()).hexdigest()
        self.assertEqual(h, expected)

    def test_ds_v2_body_format(self):
        """DS v2 body: r is a 6-digit number; hash covers b=<body>&q=."""
        import hashlib

        body = '{"act_id":"x","region":"y","uid":"z"}'
        ds = generate_ds_v2_body(body)
        parts = ds.split(",")
        self.assertEqual(len(parts), 3)
        self.assertTrue(parts[0].isdigit())
        self.assertTrue(100000 <= int(parts[1]) <= 200000)
        expected = hashlib.md5(
            f"salt={MYS_DS_SALT}&t={parts[0]}&r={parts[1]}&b={body}&q=".encode()
        ).hexdigest()
        self.assertEqual(parts[2], expected)

    def test_verify_ds_uses_bbs_salt(self):
        ds = generate_verify_ds("{}")
        parts = ds.split(",")
        import hashlib

        expected = hashlib.md5(
            f"salt={DS_SALT_BBS}&t={parts[0]}&r={parts[1]}&b={{}}&q=".encode()
        ).hexdigest()
        self.assertEqual(parts[2], expected)


class TestActIdMapping(unittest.TestCase):
    def test_four_cn_games_present(self):
        self.assertIn("hk4e_cn", ACT_IDS)
        self.assertIn("hkrpg_cn", ACT_IDS)
        self.assertIn("nap_cn", ACT_IDS)
        self.assertIn("bh3_cn", ACT_IDS)

    def test_act_ids_match_mystool_defaults(self):
        self.assertEqual(ACT_IDS["hk4e_cn"][0], "e202311201442471")
        self.assertEqual(ACT_IDS["hkrpg_cn"][0], "e202304121516551")
        self.assertEqual(ACT_IDS["nap_cn"][0], "e202406242138391")
        self.assertEqual(ACT_IDS["bh3_cn"][0], "e202306201626331")

    def test_zzz_uses_nap_base_url(self):
        self.assertEqual(ACT_IDS["nap_cn"][1], "https://act-nap-api.mihoyo.com")
        self.assertEqual(ACT_IDS["nap_cn"][2], "event/luna/zzz")

    def test_luna_url_builder(self):
        role = GameRole(
            game_biz=GameBiz.GENSHIN_CN,
            region="cn_gf01",
            game_uid="100123456",
            nickname="T",
            level=60,
        )
        info_url = checkin._luna_url(role, "info")
        self.assertIn("act_id=e202311201442471", info_url)
        self.assertIn("region=cn_gf01", info_url)
        self.assertIn("uid=100123456", info_url)
        sign_url = checkin._luna_url(role, "sign")
        self.assertEqual(sign_url, "https://api-takumi.mihoyo.com/event/luna/sign")

        zzz_role = GameRole(
            game_biz=GameBiz.ZZZ_CN,
            region="prod_gf_cn",
            game_uid="150000000",
            nickname="P",
            level=55,
        )
        zzz_sign = checkin._luna_url(zzz_role, "sign")
        self.assertEqual(zzz_sign, "https://act-nap-api.mihoyo.com/event/luna/zzz/sign")


class TestCheckIn(unittest.TestCase):
    def setUp(self):
        self.role = GameRole(
            game_biz=GameBiz.GENSHIN_CN,
            region="cn_gf01",
            game_uid="100123456",
            nickname="T",
            level=60,
        )

    def test_headers_include_ios_profile_and_signgame(self):
        headers = checkin._luna_headers("cookie=1", "dev-123", "hk4e_cn")
        self.assertEqual(headers["x-rpc-client_type"], "5")
        self.assertEqual(headers["x-rpc-channel"], "appstore")
        self.assertEqual(headers["x-rpc-device_id"], "dev-123")
        self.assertEqual(headers["x-rpc-signgame"], "hk4e")
        self.assertEqual(headers["Referer"], "https://act.mihoyo.com/")

    def test_headers_default_referer_for_other_games(self):
        headers = checkin._luna_headers("cookie=1", "dev-123", "hkrpg_cn")
        self.assertNotIn("x-rpc-signgame", headers)
        self.assertEqual(headers["Referer"], "https://webstatic.mihoyo.com/")

    def test_needs_verification(self):
        self.assertTrue(checkin._needs_verification({"risk_code": 1}))
        self.assertTrue(checkin._needs_verification({"risk_code": -5003}))
        self.assertFalse(checkin._needs_verification({}))
        self.assertFalse(checkin._needs_verification({"risk_code": 0}))

    def test_manual_verify_with_validate(self):
        vh = checkin.manual_verify("gt1", "ch2", validate="abc")
        self.assertEqual(vh["x-rpc-validate"], "abc")
        self.assertEqual(vh["x-rpc-challenge"], "ch2")
        self.assertEqual(vh["x-rpc-seccode"], "abc|jordan")

    def test_checkin_one_skips_when_signed(self):
        with patch("scripts.checkin.get_sign_info", return_value={"is_sign": 1}):
            result = checkin.checkin_one(self.role, "cookie=1", "dev")
        self.assertEqual(result["status"], "already-signed")

    def test_checkin_one_signs(self):
        with (
            patch("scripts.checkin.get_sign_info", return_value={"is_sign": 0}),
            patch(
                "scripts.checkin.sign_game",
                return_value={"risk_code": 0, "awards": [{"name": "测试奖励"}]},
            ),
            patch("scripts.checkin.get_sign_reward", return_value="测试奖励"),
        ):
            result = checkin.checkin_one(self.role, "cookie=1", "dev")
        self.assertEqual(result["status"], "signed")
        self.assertEqual(result["award"], "测试奖励")

    def test_checkin_one_verify_needed_when_no_solve(self):
        with (
            patch("scripts.checkin.get_sign_info", return_value={"is_sign": 0}),
            patch(
                "scripts.checkin.sign_game",
                side_effect=[
                    {"risk_code": 1, "gt": "g", "challenge": "c"},
                    {"risk_code": 1},
                ],
            ),
            patch("scripts.checkin.manual_verify", return_value=None),
        ):
            result = checkin.checkin_one(self.role, "cookie=1", "dev")
        self.assertEqual(result["status"], "verify-needed")

    def test_checkin_one_retries_after_verify(self):
        with (
            patch("scripts.checkin.get_sign_info", return_value={"is_sign": 0}),
            patch(
                "scripts.checkin.sign_game",
                side_effect=[
                    {"risk_code": 1, "gt": "g", "challenge": "c"},
                    {"risk_code": 0},
                ],
            ),
            patch(
                "scripts.checkin.manual_verify",
                return_value={
                    "x-rpc-validate": "v",
                    "x-rpc-challenge": "c",
                    "x-rpc-seccode": "v|jordan",
                },
            ),
            patch("scripts.checkin.get_sign_reward", return_value=None),
        ):
            result = checkin.checkin_one(self.role, "cookie=1", "dev")
        self.assertEqual(result["status"], "signed")


class TestCookieAssembly(unittest.TestCase):
    def test_build_cookie_string_keeps_auth_keys(self):
        cookies = {
            "ltoken_v2": "a",
            "ltoken": "b",
            "stoken_v2": "c",
            "stuid": "123",
            "ltuid_v2": "456",
            "account_id_v2": "789",
            "mid": "mid123",
            "login_ticket": "ticket",
            "other": "x",
        }
        s = auth.build_cookie_string(cookies)
        self.assertIn("ltoken_v2=a", s)
        self.assertIn("stoken_v2=c", s)
        self.assertIn("ltuid_v2=456", s)
        self.assertIn("account_id_v2=789", s)
        self.assertIn("mid=mid123", s)
        self.assertIn("login_ticket=ticket", s)
        self.assertNotIn("other=x", s)

    def test_is_logged_in_heuristic(self):
        self.assertTrue(auth.is_logged_in({"stoken": "x", "stuid": "1"}))
        self.assertTrue(auth.is_logged_in({"ltoken_v2": "x", "ltuid_v2": "1"}))
        self.assertFalse(auth.is_logged_in({"stoken": "x"}))
        self.assertFalse(auth.is_logged_in({}))


class TestCheckInRendering(unittest.TestCase):
    def test_render_checkin_results(self):
        console = Console(record=True, width=100)
        results = [
            {
                "game": "hk4e_cn",
                "uid": "1",
                "label": "T",
                "status": "signed",
                "award": "A",
            },
            {"game": "hkrpg_cn", "uid": "2", "label": "TB", "status": "already-signed"},
            {
                "game": "nap_cn",
                "uid": "3",
                "label": "P",
                "status": "error",
                "message": "boom",
            },
        ]
        render_checkin_results(console, results)
        out = console.export_text()
        self.assertIn("原神", out)
        self.assertIn("崩坏：星穹铁道", out)
        self.assertIn("绝区零", out)


class TestFormatting(unittest.TestCase):
    def test_format_seconds_full(self):
        self.assertEqual(format_seconds_to_time(0), "Full (已满)")
        self.assertEqual(format_seconds_to_time("0"), "Full (已满)")
        self.assertEqual(format_seconds_to_time(None), "Full / None")

    def test_format_seconds_duration(self):
        res = format_seconds_to_time(7200)  # 2 hours
        self.assertIn("2h 0m", res)
        self.assertIn("Target:", res)


class TestRoleRendering(unittest.TestCase):
    def setUp(self):
        self.console = Console(record=True, width=100)

    def test_render_genshin_status(self):
        role = GameRole(
            game_biz=GameBiz.GENSHIN_CN,
            region="cn_gf01",
            game_uid="100123456",
            nickname="Traveler",
            level=60,
        )
        note_data = {
            "current_resin": 185,
            "max_resin": 200,
            "resin_recovery_time": "7200",
            "finished_task_num": 4,
            "total_task_num": 4,
            "is_extra_task_reward_received": True,
            "remain_resin_discount_num": 3,
            "resin_discount_num_limit": 3,
            "current_home_coin": 2100,
            "max_home_coin": 2400,
            "home_coin_recovery_time": "14400",
            "transformer": {"recovery_time": {"reached": True}},
            "expeditions": [
                {"status": "Finished", "remained_time": "0"},
                {"status": "Ongoing", "remained_time": "3600"},
            ],
        }
        render_role_status(self.console, role, note_data)
        output = self.console.export_text()
        self.assertIn("Genshin Impact", output)
        self.assertIn("185/200", output)
        self.assertIn("Traveler", output)
        self.assertIn("已完成", output)

    def test_render_starrail_status(self):
        role = GameRole(
            game_biz=GameBiz.STARRAIL_CN,
            region="prod_gf_cn",
            game_uid="100987654",
            nickname="Trailblazer",
            level=70,
        )
        note_data = {
            "current_stamina": 240,
            "max_stamina": 300,
            "stamina_recover_time": 21600,
            "current_reserve_stamina": 1200,
            "current_train_score": 500,
            "max_train_score": 500,
            "weekly_cocoon_cnt": 3,
            "weekly_cocoon_limit": 3,
            "rogue_score_info": {
                "current_rogue_score": 14000,
                "max_rogue_score": 14000,
            },
            "expeditions": [{"status": "Finished", "remaining_time": 0}],
        }
        render_role_status(self.console, role, note_data)
        output = self.console.export_text()
        self.assertIn("Honkai: Star Rail", output)
        self.assertIn("240/300", output)
        self.assertIn("Trailblazer", output)

    def test_render_zzz_status(self):
        role = GameRole(
            game_biz=GameBiz.ZZZ_CN,
            region="prod_gf_cn",
            game_uid="150000000",
            nickname="Proxy",
            level=55,
        )
        note_data = {
            "energy": {"progress": {"current": 200, "max": 240}, "restore": 14400},
            "vitality": {"current": 400, "max": 400},
            "vhs_sale": {"sale_state": "SaleStateDoing"},
            "card_sign": "CardSignDone",
            "cafe_state": "CafeStateDone",
            "bounty_commission": {"num": 4, "total": 5},
        }
        render_role_status(self.console, role, note_data)
        output = self.console.export_text()
        self.assertIn("Zenless Zone Zero", output)
        self.assertIn("200/240", output)
        self.assertIn("Proxy", output)
        self.assertIn("400/400", output)
        self.assertIn("已享用", output)
        self.assertIn("已刮", output)
        self.assertIn("营业中", output)
        self.assertIn("4/5", output)


class TestCookieResolution(unittest.TestCase):
    def test_explicit_cookie_resolution(self):
        cookie, src = CookieExtractor.resolve_best_cookie(
            "ltoken_v2=test; ltuid_v2=123"
        )
        self.assertEqual(cookie, "ltoken_v2=test; ltuid_v2=123")
        self.assertIn("CLI Argument", src)

    @patch.dict("os.environ", {"MIHOYO_COOKIE": "ltoken_v2=env_cookie; ltuid_v2=999"})
    def test_env_cookie_resolution(self):
        cookie, src = CookieExtractor.resolve_best_cookie(None)
        self.assertEqual(cookie, "ltoken_v2=env_cookie; ltuid_v2=999")
        self.assertIn("Environment Variable", src)


class TestGameFilter(unittest.TestCase):
    """Regression tests: game matching must be exact-alias, not substring."""

    def test_exact_aliases(self):
        from scripts.main import _parse_game_filter

        self.assertEqual(_parse_game_filter("genshin"), ["hk4e_cn", "hk4e_global"])
        self.assertEqual(_parse_game_filter("YS"), ["hk4e_cn", "hk4e_global"])
        self.assertEqual(_parse_game_filter("原神"), ["hk4e_cn", "hk4e_global"])
        self.assertEqual(_parse_game_filter("绝区零"), ["nap_cn", "nap_global"])
        self.assertEqual(_parse_game_filter("星穹铁道"), ["hkrpg_cn", "hkrpg_global"])
        self.assertIsNone(_parse_game_filter(None))
        self.assertIsNone(_parse_game_filter(""))

    def test_substring_lookalikes_are_rejected(self):
        from scripts.main import _parse_game_filter

        for lookalike in ("keys", "mystery", "srs", "system"):
            with self.assertRaises(SystemExit):
                _parse_game_filter(lookalike)


class TestSaveCookieMerge(unittest.TestCase):
    """Regression test: save-cookie must not wipe device fields written by login."""

    def test_save_cookie_preserves_device_fields(self):
        import tempfile
        from pathlib import Path

        from scripts import cookie_extractor

        with tempfile.TemporaryDirectory() as td:
            fake_config = Path(td) / "config.json"
            fake_config.write_text(
                '{"cookie": "old", "device_id": "dev-1", "device_fp": "fp-1"}',
                encoding="utf-8",
            )
            with patch.object(cookie_extractor, "CONFIG_FILE", fake_config):
                CookieExtractor.save_cookie("ltoken_v2=new")
            data = json.loads(fake_config.read_text(encoding="utf-8"))
            self.assertEqual(data["cookie"], "ltoken_v2=new")
            self.assertEqual(data["device_id"], "dev-1")
            self.assertEqual(data["device_fp"], "fp-1")


class TestRegionFiltering(unittest.TestCase):
    """Ensure only configured regions (CN vs Global) are queried/checked in."""

    def test_resolve_configured_regions_auto(self):
        with (
            patch.object(CookieExtractor, "read_env_file", return_value={}),
            patch.dict(os.environ, {}, clear=False),
        ):
            os.environ.pop("MIHOYO_REGION", None)
            os.environ.pop("MIHOYO_REGIONS", None)

            self.assertEqual(
                CookieExtractor.resolve_configured_regions("ENV File (.env)"),
                {"cn"},
            )
            self.assertEqual(
                CookieExtractor.resolve_configured_regions(
                    "Environment Variable (HOYOLAB_COOKIE)"
                ),
                {"global"},
            )
            with patch(
                "scripts.cookie_extractor.read_starward_regions",
                return_value={"cn"},
            ):
                self.assertEqual(
                    CookieExtractor.resolve_configured_regions(
                        "Starward Database (C:/Games/Starward/StarwardDatabase.db)"
                    ),
                    {"cn"},
                )

    def test_resolve_configured_regions_explicit_and_env(self):
        with patch.object(
            CookieExtractor, "read_env_file", return_value={"MIHOYO_REGION": "global"}
        ):
            self.assertEqual(
                CookieExtractor.resolve_configured_regions("ENV File (.env)"),
                {"global"},
            )
            self.assertEqual(
                CookieExtractor.resolve_configured_regions(
                    "ENV File (.env)", explicit_region="all"
                ),
                {"cn", "global"},
            )

    def test_client_skips_unconfigured_region(self):
        from scripts.client import HoyolabClient, HyperionClient, MiHoYoClient

        client = MiHoYoClient(cookie="ltoken_v2=x")
        with (
            patch.object(HyperionClient, "get_game_roles", return_value=[]) as cn_mock,
            patch.object(HoyolabClient, "get_game_roles", return_value=[]) as os_mock,
        ):
            client.get_game_roles(regions={"cn"})
            cn_mock.assert_called_once()
            os_mock.assert_not_called()

        with (
            patch.object(HyperionClient, "get_game_roles", return_value=[]) as cn_mock,
            patch.object(HoyolabClient, "get_game_roles", return_value=[]) as os_mock,
        ):
            client.get_game_roles(regions={"global"})
            cn_mock.assert_not_called()
            os_mock.assert_called_once()

    def test_checkin_games_skips_when_only_global_configured(self):
        from scripts.checkin import checkin_games

        fake_client = MagicMock()
        self.assertEqual(
            checkin_games(fake_client, cookie="x", regions={"global"}), []
        )
        fake_client.get_game_roles.assert_not_called()


class TestPausedStatusGames(unittest.TestCase):
    """Ensure paused-game filtering skips configured games unless overridden."""

    def setUp(self):
        self.roles = [
            GameRole(
                game_biz=GameBiz.GENSHIN_CN,
                region="cn_gf01",
                game_uid="1",
                nickname="T",
                level=60,
            ),
            GameRole(
                game_biz=GameBiz.ZZZ_CN,
                region="prod_gf_cn",
                game_uid="2",
                nickname="P",
                level=60,
            ),
            GameRole(
                game_biz=GameBiz.BH3_CN,
                region="pc01",
                game_uid="3",
                nickname="C",
                level=88,
            ),
        ]

    def test_default_status_includes_all_games_when_unpaused(self):
        from scripts.main import _filter_paused_status_roles

        active, skipped = _filter_paused_status_roles(self.roles, biz_filter=None)
        self.assertEqual(
            [r.game_biz for r in active],
            [GameBiz.GENSHIN_CN, GameBiz.ZZZ_CN, GameBiz.BH3_CN],
        )
        self.assertEqual(skipped, [])

    def test_paused_game_skipped_unless_explicitly_requested(self):
        from scripts import main as main_mod

        with patch.object(
            main_mod,
            "PAUSED_STATUS_GAME_BIZ",
            frozenset({GameBiz.ZZZ_CN, GameBiz.ZZZ_GLOBAL}),
        ):
            active, skipped = main_mod._filter_paused_status_roles(
                self.roles, biz_filter=None
            )
            self.assertEqual(
                [r.game_biz for r in active], [GameBiz.GENSHIN_CN, GameBiz.BH3_CN]
            )
            self.assertEqual([r.game_biz for r in skipped], [GameBiz.ZZZ_CN])

            zzz_only = [self.roles[1]]
            active2, skipped2 = main_mod._filter_paused_status_roles(
                zzz_only, biz_filter=["nap_cn", "nap_global"]
            )
            self.assertEqual([r.game_biz for r in active2], [GameBiz.ZZZ_CN])
            self.assertEqual(skipped2, [])


class TestStarwardDeviceProfile(unittest.TestCase):
    """Mirror Starward 0.19+ GameRecordClientBase UA and device headers."""

    def setUp(self):
        self.device_info = {
            "bbs_device_id": "bbs-dev-1",
            "device_fp": "fp-123",
            "bbs_device_fp": "fp-cn-456",
            "ext_fields": {
                "manufacturer": "xiaomi",
                "model": "2407FRK8EC",
                "osVersion": "15",
                "deviceInfo": "Redmi/vermeer/vermeer/AP3A.240905.015.A2:user/release-keys",
            },
        }

    def test_dynamic_ua_and_device_headers(self):
        from scripts.client import HyperionClient

        client = HyperionClient(
            cookie="ltoken_v2=x",
            device_id="fallback-id",
            device_fp="fallback-fp",
            device_info=self.device_info,
        )
        self.assertIn("Android 15; 2407FRK8EC Build/AP3A.240905.015.A2", client.ua_content)
        self.assertIn("miHoYoBBS/2.119.2", client.ua_content)

        headers = client._device_headers()
        self.assertEqual(headers["x-rpc-device_id"], "bbs-dev-1")
        self.assertEqual(headers["x-rpc-device_fp"], "fp-cn-456")
        self.assertEqual(headers["x-rpc-device_name"], "Xiaomi%202407FRK8EC")
        self.assertEqual(headers["x-rpc-device_model"], "2407FRK8EC")
        self.assertEqual(headers["x-rpc-sys_version"], "15")
        self.assertEqual(headers["x-rpc-channel"], "miyousheluodi")

    def test_zzz_daily_note_headers_match_starward(self):
        from scripts.client import HyperionClient

        client = HyperionClient(
            cookie="ltoken_v2=x",
            device_id="fallback-id",
            device_fp="fallback-fp",
            device_info=self.device_info,
        )
        role = GameRole(
            game_biz=GameBiz.ZZZ_CN,
            region="prod_gf_cn",
            game_uid="27943197",
            nickname="Proxy",
            level=60,
        )
        captured = {}

        def fake_get(url, headers=None, timeout=15):
            captured["url"] = url
            captured["headers"] = headers
            resp = MagicMock()
            resp.json.return_value = {"retcode": 0, "data": {"ok": True}}
            return resp

        with patch.object(client._http, "get", side_effect=fake_get):
            data = client.get_zzz_daily_note(role)

        self.assertEqual(data, {"ok": True})
        self.assertEqual(captured["headers"]["x-rpc-lang"], "zh-cn")
        self.assertEqual(captured["headers"]["x-rpc-language"], "zh-cn")
        self.assertEqual(captured["headers"]["x-rpc-channel"], "miyousheluodi")
        self.assertEqual(captured["headers"]["x-rpc-device_fp"], "fp-cn-456")
        self.assertNotIn("x-rpc-client_type", captured["headers"])


if __name__ == "__main__":
    unittest.main()
