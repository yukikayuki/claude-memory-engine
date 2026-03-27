"""claude-memory CLI: セットアップとメンテナンス"""

import json
import plistlib
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path


def _get_uv_path() -> str:
    uv = shutil.which("uv")
    if not uv:
        print("Error: uv が見つかりません。https://docs.astral.sh/uv/ を参照してインストールしてください。", file=sys.stderr)
        sys.exit(1)
    return uv


def _get_install_dir() -> Path:
    """パッケージのインストールディレクトリを返す。"""
    return Path(__file__).resolve().parent.parent


def _is_memory_hook(entry: dict) -> bool:
    """hookエントリがmemory-engineのものかを構造的に判定する。"""
    for hook in entry.get("hooks") or []:
        cmd = hook.get("command") or ""
        if "claude-memory" in cmd:
            return True
    return False


def cmd_setup():
    """hooks と launchd を設定する。"""
    install_dir = _get_install_dir()
    uv_path = _get_uv_path()

    # 1. Claude Code hooks（既存hookを保持してマージ）
    settings_path = Path.home() / ".claude" / "settings.json"
    settings = {}
    if settings_path.exists():
        settings = json.loads(settings_path.read_text())

    stop_cmd = f"{uv_path} run --directory {install_dir} claude-memory-stop"
    prompt_cmd = f"{uv_path} run --directory {install_dir} claude-memory-prompt"

    hooks = settings.get("hooks", {})

    stop_entry = {"hooks": [{"type": "command", "command": stop_cmd, "timeout": 120}]}
    prompt_entry = {"hooks": [{"type": "command", "command": prompt_cmd, "timeout": 30}]}

    # 既存のmemory-engine hookを除外してから追加
    hooks["Stop"] = [e for e in hooks.get("Stop", []) if not _is_memory_hook(e)] + [stop_entry]
    hooks["UserPromptSubmit"] = [e for e in hooks.get("UserPromptSubmit", []) if not _is_memory_hook(e)] + [prompt_entry]
    settings["hooks"] = hooks

    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
    print(f"✓ hooks を {settings_path} に設定しました")

    # 2. launchd plist
    plist_path = Path.home() / "Library" / "LaunchAgents" / "com.claude.memory-engine.plist"
    plist = {
        "Label": "com.claude.memory-engine",
        "ProgramArguments": [uv_path, "run", "--directory", str(install_dir), "claude-memory-server"],
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": "/tmp/memory-engine-stdout.log",
        "StandardErrorPath": "/tmp/memory-engine-stderr.log",
        "EnvironmentVariables": {
            "PATH": f"{Path(uv_path).parent}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
        },
    }
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    with open(plist_path, "wb") as f:
        plistlib.dump(plist, f)
    print(f"✓ launchd plist を {plist_path} に作成しました")

    # 3. memory-search skill
    skill_dir = Path.home() / ".claude" / "skills" / "memory-search"
    skill_dir.mkdir(parents=True, exist_ok=True)
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text(textwrap.dedent("""\
        ---
        description: 過去のセッション記録から関連する会話を検索する。以前に解決した問題や議論した内容を思い出したい時に使う。
        user-invocable: true
        arguments: query
        ---

        # Memory Search

        過去のセッションの会話履歴から、指定されたクエリに関連する記憶を検索します。

        ## 実行方法

        以下のコマンドを Bash で実行し、結果をユーザーに表示してください:

        ```bash
        echo '{"query": "$ARGUMENTS"}' | uv run --directory ~/.claude/memory-engine claude-memory-search
        ```
    """))
    print(f"✓ スキル を {skill_md} に作成しました")

    print()
    print("セットアップ完了。以下のコマンドでサーバーを起動してください:")
    print(f"  launchctl load {plist_path}")


def cmd_status():
    """サーバーの状態を表示する。"""
    import urllib.request
    from claude_memory_engine.config import SERVER_URL

    try:
        with urllib.request.urlopen(f"{SERVER_URL}/health", timeout=5) as resp:
            json.loads(resp.read())
            print(f"サーバー: 稼働中 ({SERVER_URL})")
    except Exception:
        print(f"サーバー: 停止中 ({SERVER_URL})")

    from claude_memory_engine.storage import DB_PATH
    if DB_PATH.exists():
        size_mb = DB_PATH.stat().st_size / 1024 / 1024
        print(f"DB: {DB_PATH} ({size_mb:.1f} MB)")

        from claude_memory_engine.storage import get_connection, init_db
        conn = get_connection()
        try:
            init_db(conn)
            total = conn.execute("SELECT count(*) FROM memories").fetchone()[0]
            with_emb = conn.execute("SELECT count(*) FROM memories WHERE embedding IS NOT NULL").fetchone()[0]
            sessions = conn.execute("SELECT count(*) FROM processed_sessions").fetchone()[0]
            print(f"メモリ: {total} 件 (embedding付き: {with_emb})")
            print(f"セッション: {sessions} 件")
        finally:
            conn.close()
    else:
        print("DB: 未作成")


def cmd_uninstall():
    """hooks と launchd を解除する。"""
    plist_path = Path.home() / "Library" / "LaunchAgents" / "com.claude.memory-engine.plist"
    if plist_path.exists():
        subprocess.run(["launchctl", "unload", str(plist_path)], capture_output=True)
        plist_path.unlink()
        print("✓ launchd plist を削除しました")

    settings_path = Path.home() / ".claude" / "settings.json"
    if settings_path.exists():
        settings = json.loads(settings_path.read_text())
        hooks = settings.get("hooks", {})
        changed = False
        for key in ["Stop", "UserPromptSubmit"]:
            original = hooks.get(key, [])
            filtered = [e for e in original if not _is_memory_hook(e)]
            if len(filtered) != len(original):
                changed = True
            if filtered:
                hooks[key] = filtered
            else:
                hooks.pop(key, None)
        if changed:
            settings["hooks"] = hooks
            settings_path.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
            print("✓ hooks を削除しました")

    print("✓ アンインストール完了（DBは保持されています）")


def cmd_bulk_ingest():
    """既存セッションを一括で DB に取り込む。"""
    from claude_memory_engine.ingest import local_ingest, server_ingest

    projects_dir = Path.home() / ".claude" / "projects"
    if not projects_dir.exists():
        print("セッションディレクトリが見つかりません", file=sys.stderr)
        return

    files = sorted(projects_dir.glob("*/*.jsonl"))
    # サブエージェントの transcript は除外
    files = [f for f in files if "/subagents/" not in str(f)]
    if not files:
        print("取り込み対象のセッションが見つかりません")
        return

    print(f"{len(files)} 件のセッションを検出")
    ingested = 0
    skipped = 0

    for f in files:
        session_id = f.stem
        transcript_path = str(f)
        if server_ingest(transcript_path, session_id, timeout=120):
            ingested += 1
        else:
            local_ingest(transcript_path, session_id)
            ingested += 1
        # 進捗表示
        print(f"\r  {ingested}/{len(files)} 完了", end="", flush=True)

    print(f"\n✓ {ingested} セッションを取り込みました")


COMMANDS = {
    "setup": ("hooks・launchd・スキルを設定", cmd_setup),
    "status": ("サーバー・DB の状態を表示", cmd_status),
    "bulk-ingest": ("既存セッションを一括で DB に取り込む", cmd_bulk_ingest),
    "uninstall": ("hooks・launchd を解除", cmd_uninstall),
}


def main():
    args = sys.argv[1:]
    if not args or args[0] not in COMMANDS:
        print("Usage: claude-memory <command>")
        print()
        for name, (desc, _) in COMMANDS.items():
            print(f"  {name:12s}  {desc}")
        sys.exit(1)

    _, handler = COMMANDS[args[0]]
    handler()
