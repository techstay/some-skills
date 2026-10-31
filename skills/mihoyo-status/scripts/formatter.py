"""Formatting utilities for rendering game status and stamina tables in terminal."""

from datetime import datetime, timedelta
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from scripts.client import GameRole


def format_seconds_to_time(seconds: int | str | None) -> str:
    """Format seconds into human-readable duration and target completion time."""
    if seconds is None:
        return "Full / None"
    try:
        sec = int(seconds)
    except (ValueError, TypeError):
        return str(seconds)

    if sec <= 0:
        return "Full (已满)"

    hours = sec // 3600
    minutes = (sec % 3600) // 60
    target_dt = datetime.now() + timedelta(seconds=sec)
    time_str = target_dt.strftime("%H:%M")

    if hours > 24:
        days = hours // 24
        rem_hours = hours % 24
        return f"{days}d {rem_hours}h {minutes}m (Target: {target_dt.strftime('%m-%d %H:%M')})"
    return f"{hours}h {minutes}m (Target: {time_str})"


def render_role_status(console: Console, role: GameRole, note: dict[str, Any]) -> None:
    """Render detailed status for a single game role."""
    biz = role.game_biz
    header = f"[bold cyan]{role.game_display_name}[/bold cyan] - [yellow]{role.nickname}[/yellow] (UID: {role.game_uid} | Lv.{role.level} | Server: {role.region})"

    if biz.startswith("hk4e"):
        # Genshin Impact
        cur_resin = note.get("current_resin", 0)
        max_resin = note.get("max_resin", 200)
        rec_time = note.get("resin_recovery_time")
        finished_tasks = note.get("finished_task_num", 0)
        total_tasks = note.get("total_task_num", 4)
        task_reward = note.get("is_extra_task_reward_received", False)
        resin_discount = note.get("remain_resin_discount_num", 0)
        resin_discount_limit = note.get("resin_discount_num_limit", 3)
        home_coin = note.get("current_home_coin", 0)
        max_home_coin = note.get("max_home_coin", 2400)
        coin_rec_time = note.get("home_coin_recovery_time")
        transformer = note.get("transformer", {}).get("recovery_time", {})
        transformer_reached = (
            transformer.get("reached", False) if transformer else False
        )

        table = Table(box=None, show_header=False, pad_edge=False)
        table.add_column("Key", style="bold green", width=22)
        table.add_column("Value", style="white")

        table.add_row(
            "⚡ 原粹树脂 (Resin):",
            f"[bold]{cur_resin}/{max_resin}[/bold] (回满时间: {format_seconds_to_time(rec_time)})",
        )
        table.add_row(
            "🎯 每日委托 (Daily):",
            f"{finished_tasks}/{total_tasks} [{'green' if task_reward else 'yellow'}](额外奖励: {'已领' if task_reward else '未领'})[/]",
        )
        table.add_row(
            "⚔️ 周本减半 (Discount):", f"{resin_discount}/{resin_discount_limit} 次剩余"
        )
        table.add_row(
            "🏡 洞天宝钱 (Home Coin):",
            f"{home_coin}/{max_home_coin} (回满: {format_seconds_to_time(coin_rec_time)})",
        )
        table.add_row(
            "🔄 参量质变仪 (Transformer):",
            "[green]可用 (Ready)[/green]"
            if transformer_reached
            else "[dim]冷却中 (CD)[/dim]",
        )

        # Expeditions
        expeditions = note.get("expeditions", [])
        if expeditions:
            exp_text = []
            for i, exp in enumerate(expeditions, start=1):
                status = exp.get("status")
                rem = exp.get("remained_time", 0)
                status_str = (
                    "[green]已完成[/green]"
                    if status == "Finished" or int(rem) <= 0
                    else f"[yellow]探索中 ({format_seconds_to_time(rem)})[/yellow]"
                )
                exp_text.append(f"#{i}: {status_str}")
            table.add_row("🧭 探索派遣 (Expeditions):", ", ".join(exp_text))

        console.print(Panel(table, title=header, expand=False, border_style="cyan"))

    elif biz.startswith("hkrpg"):
        # Honkai: Star Rail
        cur_stamina = note.get("current_stamina", 0)
        max_stamina = note.get("max_stamina", 300)
        rec_time = note.get("stamina_recover_time")
        reserve_stamina = note.get("current_reserve_stamina", 0)
        train_score = note.get("current_train_score", 0)
        max_train_score = note.get("max_train_score", 500)
        cocoon_cnt = note.get("weekly_cocoon_cnt", 0)
        cocoon_limit = note.get("weekly_cocoon_limit", 3)
        rogue_info = note.get("rogue_score_info", {})
        cur_rogue = rogue_info.get("current_rogue_score", 0)
        max_rogue = rogue_info.get("max_rogue_score", 14000)

        table = Table(box=None, show_header=False, pad_edge=False)
        table.add_column("Key", style="bold magenta", width=22)
        table.add_column("Value", style="white")

        table.add_row(
            "⚡ 开拓力 (Stamina):",
            f"[bold]{cur_stamina}/{max_stamina}[/bold] (后备: {reserve_stamina} | 回满: {format_seconds_to_time(rec_time)})",
        )
        table.add_row("🎯 每日实训 (Daily):", f"{train_score}/{max_train_score}")
        table.add_row("⚔️ 历战余响 (Cocoon):", f"{cocoon_cnt}/{cocoon_limit} 次剩余")
        table.add_row("🪐 差分/模拟宇宙 (Rogue):", f"{cur_rogue}/{max_rogue}")

        # Expeditions
        expeditions = note.get("expeditions", [])
        if expeditions:
            exp_text = []
            for i, exp in enumerate(expeditions, start=1):
                status = exp.get("status")
                rem = exp.get("remaining_time", 0)
                status_str = (
                    "[green]已完成[/green]"
                    if status == "Finished" or int(rem) <= 0
                    else f"[yellow]委托中 ({format_seconds_to_time(rem)})[/yellow]"
                )
                exp_text.append(f"#{i}: {status_str}")
            table.add_row("🧭 派遣委托 (Expeditions):", ", ".join(exp_text))

        console.print(Panel(table, title=header, expand=False, border_style="magenta"))

    elif biz.startswith("nap"):
        # Zenless Zone Zero (field names mirror Starward's ZZZDailyNote model)
        energy = note.get("energy") or {}
        progress = energy.get("progress") or {}
        cur_energy = progress.get("current", 0)
        max_energy = progress.get("max", 240)
        rec_time = energy.get("restore")
        vitality = note.get("vitality") or {}
        cur_eng = vitality.get("current", 0)
        max_eng = vitality.get("max", 400)
        vhs_sale = (note.get("vhs_sale") or {}).get("sale_state", "")
        card_sign = note.get("card_sign", "")
        cafe_state = note.get("cafe_state", "")
        bounty = note.get("bounty_commission") or {}
        bounty_num = bounty.get("num", 0)
        bounty_total = bounty.get("total", 0)

        vhs_text = {
            "SaleStateNo": "未开始",
            "SaleStateDoing": "营业中",
            "SaleStateDone": "已结算",
        }.get(vhs_sale, vhs_sale or "未知")

        table = Table(box=None, show_header=False, pad_edge=False)
        table.add_column("Key", style="bold yellow", width=22)
        table.add_column("Value", style="white")

        table.add_row(
            "⚡ 绝区零电量 (Battery):",
            f"[bold]{cur_energy}/{max_energy}[/bold] (回满时间: {format_seconds_to_time(rec_time)})",
        )
        table.add_row("🎯 今日活跃度 (Vitality):", f"{cur_eng}/{max_eng}")
        table.add_row(
            "☕ 今日咖啡 (Coffee):",
            "[green]已享用[/green]"
            if cafe_state == "CafeStateDone"
            else "[yellow]未享用[/yellow]",
        )
        table.add_row(
            "🎟️ 刮刮卡 (Card Sign):",
            "[green]已刮[/green]"
            if card_sign == "CardSignDone"
            else "[yellow]未刮[/yellow]",
        )
        table.add_row("📼 录像带营收 (VHS):", f"{vhs_text}")
        if bounty_total > 0 or bounty_num > 0:
            table.add_row("🌀 零号空洞悬赏 (Bounty):", f"{bounty_num}/{bounty_total}")

        console.print(Panel(table, title=header, expand=False, border_style="yellow"))

    elif biz.startswith("bh3"):
        # Honkai Impact 3rd
        cur_stamina = note.get("current_stamina", 0)
        max_stamina = note.get("max_stamina", 240)
        rec_time = note.get("stamina_recover_time")
        train_score = note.get("current_train_score", 0)
        max_train_score = note.get("max_train_score", 600)

        table = Table(box=None, show_header=False, pad_edge=False)
        table.add_column("Key", style="bold red", width=22)
        table.add_column("Value", style="white")

        table.add_row(
            "⚡ 体力 (Stamina):",
            f"[bold]{cur_stamina}/{max_stamina}[/bold] (回满时间: {format_seconds_to_time(rec_time)})",
        )
        table.add_row("🎯 每日训练 (Daily):", f"{train_score}/{max_train_score}")

        battle_field = note.get("battle_field", {})
        if battle_field:
            cur_reward = battle_field.get("cur_reward", 0)
            max_reward = battle_field.get("max_reward", 0)
            table.add_row("⚔️ 战场 (Battle Field):", f"{cur_reward}/{max_reward} 奖励")
        ultra = note.get("ultra_endless", {})
        if ultra:
            table.add_row(
                "🕳️ 深渊 (Ultra Endless):",
                f"Lv.{ultra.get('group_level', '-')} 挑战分 {ultra.get('challenge_score', 0)}",
            )

        console.print(Panel(table, title=header, expand=False, border_style="red"))


def render_checkin_results(console: Console, results: list[dict[str, Any]]) -> None:
    """Render the daily check-in report for all attempted games."""
    if not results:
        console.print("[dim]No games were eligible for check-in.[/dim]")
        return

    table = Table(title="☀️ 每日签到结果", box=None, pad_edge=False)
    table.add_column("游戏", style="bold cyan")
    table.add_column("UID", style="yellow")
    table.add_column("状态", style="white")
    table.add_column("说明", style="dim")

    for r in results:
        game_biz = r.get("game", "")
        game_name = {
            "hk4e_cn": "原神",
            "hkrpg_cn": "崩坏：星穹铁道",
            "nap_cn": "绝区零",
            "bh3_cn": "崩坏3",
        }.get(game_biz, game_biz)
        status = r.get("status")
        if status == "signed":
            status_text = "[bold green]✅ 签到成功[/bold green]"
            note = f"领取: {r.get('award', '-')}"
        elif status == "already-signed":
            status_text = "[dim]⏭️ 今日已签到[/dim]"
            note = "-"
        elif status == "verify-needed":
            status_text = "[bold yellow]🛡️ 需人工验证[/bold yellow]"
            note = "触发验证码，请运行 `mihoyo-status verify` 后重试"
        elif status == "error":
            status_text = "[bold red]❌ 失败[/bold red]"
            note = r.get("message", "unknown")
        else:
            status_text = status
            note = r.get("message", "-")
        table.add_row(game_name, r.get("uid", "-"), status_text, note)

    console.print(table)
