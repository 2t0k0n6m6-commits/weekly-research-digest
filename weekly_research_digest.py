#!/usr/bin/env python3
"""週次研究論文ダイジェスト（化学 × AI 交差点フォーカス）スクリプト.

3つの研究論文リポジトリ（daily-ai-papers / weekly-xafs-research / daily-inorganic-chem-papers）の
直近7日間の reports/YYYY-MM-DD.md を横断収集・重複排除し、
「化学（無機・触媒・XAFS/分光・材料・分子）× AI/ML」の交差点論文と今週の必読TOP5、
頻出キーワード・手法トレンドを Markdown / JSON で出力します。

Python 3.12+ の標準ライブラリのみで動作します。
"""

from __future__ import annotations

import argparse
from collections import Counter
import dataclasses
import datetime as dt
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")
USER_AGENT = "weekly-research-digest/1.0 (https://github.com/2t0k0n6m6-commits/weekly-research-digest)"

SOURCE_REPOS: list[tuple[str, str, str]] = [
    ("ai", "2t0k0n6m6-commits/daily-ai-papers", "🤖 AI論文"),
    ("xafs", "2t0k0n6m6-commits/weekly-xafs-research", "🔬 XAFS論文（週次）"),
    ("inorg", "2t0k0n6m6-commits/daily-inorganic-chem-papers", "🧪 無機化学・触媒"),
]

CHEMISTRY_AXIS = "化学（触媒・材料・分子・分光）"
AI_AXIS = "AI・ML（機械学習・生成AI・LLM・MLIP）"

AXIS_PATTERNS: dict[str, re.Pattern[str]] = {
    CHEMISTRY_AXIS: re.compile(
        r"\b(?:chem|chemistry|chemical|oer|her|orr|co2rr|no3rr|nrr|pemwe|sac|mof|cof"
        r"|xafs|xanes|exafs|xas|feff|fdmnes|herfd|rixs|qxafs|sqxas|operando|drifts|seiras|raman|xps|eels|nmr)\b"
        r"|cataly|electrocataly|photocataly|water splitting|electrolysis|oxide|zeolite"
        r"|single-atom|nanocatalyst|battery|solid-state|electrolyte|crystal|materials design|materials science"
        r"|inverse materials|perovskite|alloy|molecul|polymer|synthesis|ligand|coordination complex|metal complex"
        r"|reaction pathway|transition state|synchrotron|x-ray absorption|spectroscop"
        r"|化学|触媒|無機|有機|分子|合成|結晶|材料設計|材料科学|電池|電解|放射光|分光|吸収端",
        re.IGNORECASE,
    ),
    AI_AXIS: re.compile(
        r"\b(?:llm|llms|mlip|mlips|gnn|gnns|vae|gan|ai|ml|rl)\b"
        r"|machine learning|machine-learning|deep learning|reinforcement learning|diffusion model"
        r"|neural network|graph neural|foundation model|large language model|interatomic potential"
        r"|bayesian optimization|active learning|generative model|generative diffusion"
        r"|autonomous lab|self-driving lab|surrogate model|transformer|ai agent|agentic"
        r"|機械学習|深層学習|強化学習|拡散モデル|生成AI|基盤モデル|ベイズ最適化|自律実験|ニューラルネット",
        re.IGNORECASE,
    ),
}

TREND_KEYWORDS: list[tuple[str, str]] = [
    ("AI / ML / 深層学習 / 基盤モデル", r"machine learning|deep learning|neural network|foundation model|\bml\b|\bai\b|機械学習|深層学習|基盤モデル"),
    ("MLIP / 機械学習ポテンシャル", r"\bmlip\b|interatomic potential|machine-learning potential|機械学習ポテンシャル"),
    ("逆材料設計 / 結晶・分子生成（拡散/生成モデル）", r"materials design|inverse materials|crystal generation|molecular generation|diffusion model|結晶構造|分子生成|拡散モデル"),
    ("LLM / AIエージェント × 化学・研究", r"\bllm\b|large language model|agent|autonomous lab|self-driving|自律実験"),
    ("ベイズ最適化 / Active Learning / 強化学習", r"bayesian|active learning|reinforcement learning|ベイズ最適化|強化学習"),
    ("GNN / グラフニューラルネット", r"\bgnn\b|graph neural"),
    ("XANES / EXAFS / XAFS・分光解析", r"\bxanes\b|\bexafs\b|\bxafs\b|\bxas\b|\bsqxas\b|spectroscop|分光"),
    ("operando / in situ 計測", r"\boperando\b|\bin situ\b"),
    ("水電解 / OER / HER / CO2RR / 触媒", r"\boer\b|\bher\b|co2rr|cataly|electrocataly|触媒"),
    ("電池 / 固体電解質 / エネルギー材料", r"battery|electrolyte|solid-state|cathode|anode|電池"),
    ("DFT / 第一原理計算", r"\bdft\b|density functional|第一原理"),
]


@dataclasses.dataclass
class PaperRecord:
    title: str
    title_ja: str
    url: str
    venue: str
    pub_date: str
    score: float
    summary: str
    category: str
    source_repos: set[str] = dataclasses.field(default_factory=set)
    report_dates: set[str] = dataclasses.field(default_factory=set)
    axes: list[str] = dataclasses.field(default_factory=list)
    weekly_score: float = 0.0

    @property
    def is_crossover(self) -> bool:
        """化学とAIの両軸にまたがる交差点論文かどうかを判定する."""
        if CHEMISTRY_AXIS in self.axes and AI_AXIS in self.axes:
            return True
        return "ai" in self.source_repos and bool(self.source_repos & {"xafs", "inorg"})


def _fetch_repo_file(repo_slug: str, path_in_repo: str, timeout: int = 15) -> str | None:
    """GitHub Contents API (raw) を優先してファイルを取得し、必要なら raw.githubusercontent.com へフォールバック."""
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    api_url = f"https://api.github.com/repos/{repo_slug}/contents/{path_in_repo}"
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github.raw+json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        req = urllib.request.Request(api_url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        if exc.code not in {403, 429}:
            raise

    # フォールバック: raw.githubusercontent.com
    raw_url = f"https://raw.githubusercontent.com/{repo_slug}/main/{path_in_repo}"
    try:
        req = urllib.request.Request(raw_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def _clean_md(text: str) -> str:
    t = re.sub(r"<br\s*/?>", " ", text)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = t.replace("**", "").replace("*", "").replace("`", "")
    return " ".join(t.split()).strip()


def _extract_first_url(text: str) -> str:
    m = re.search(r"\]\((https?://[^)\s]+)\)", text)
    return m.group(1).strip() if m else ""


def _extract_score(text: str) -> float:
    for pat in (r"統合スコア\s*([0-9]+(?:\.[0-9]+)?)", r"\*\*([0-9]+(?:\.[0-9]+)?)\*\*", r"スコア\*\*:\s*([0-9]+(?:\.[0-9]+)?)"):
        m = re.search(pat, text)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                pass
    return 0.0


def parse_report_markdown(
    md_text: str,
    repo_key: str,
    report_date: str,
) -> list[PaperRecord]:
    """daily-ai-papers / weekly-xafs-research / daily-inorganic-chem-papers のレポートを統一パースする."""
    records: list[PaperRecord] = []
    current_h2 = ""
    current_section = ""
    lines = md_text.splitlines()

    # 1. TOP3 詳細ブロック（XAFS / 無機化学レポート用）
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("### ") and re.match(r"^###\s+\d+\.\s+", line):
            title = re.sub(r"^###\s+\d+\.\s+", "", line).strip()
            block: list[str] = []
            j = i + 1
            while j < len(lines) and not lines[j].startswith(("### ", "## ")):
                block.append(lines[j])
                j += 1
            blob = "\n".join(block)
            score = _extract_score(blob)
            url = _extract_first_url(blob)
            venue_m = re.search(r"\*\*掲載誌\s*/\s*公開日\*\*:\s*([^\n|]+)", blob)
            venue_raw = venue_m.group(1).strip() if venue_m else ""
            pub_m = re.search(r"(\d{4}-\d{2}-\d{2})", venue_raw)
            pub_date = pub_m.group(1) if pub_m else ""
            venue = re.sub(r"\s*\(\d{4}-\d{2}-\d{2}\)\s*", "", venue_raw).strip()
            abs_m = re.search(r"\*\*Abstract\*\*:\s*(.+)", blob)
            summary = abs_m.group(1).strip() if abs_m else ""
            cat_m = re.search(r"\*\*分野\*\*:\s*([^|\n]+)", blob)
            cat = cat_m.group(1).strip() if cat_m else ""
            if title:
                records.append(
                    PaperRecord(
                        title=title,
                        title_ja="",
                        url=url,
                        venue=venue,
                        pub_date=pub_date,
                        score=score,
                        summary=summary[:260],
                        category=cat,
                        source_repos={repo_key},
                        report_dates={report_date},
                    )
                )
            i = j
            continue
        i += 1

    # 2. Markdown 表形式行の抽出（3リポジトリ共通）
    for line in lines:
        s = line.strip()
        if s.startswith("## "):
            current_h2 = s.lstrip("#").strip()
            current_section = ""
            continue
        if s.startswith("### "):
            current_section = s.lstrip("#").strip()
            continue
        if not s.startswith("|") or s.startswith("|---") or s.startswith("| :---") or s.startswith("| :---:") or s.startswith("|---:"):
            continue
        # AI論文の冒頭TOP3ハイライト表は列構成が異なるかつ下の6分野表と重複するためスキップ
        if repo_key == "ai" and ("TOP 3" in current_h2 or not current_section):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 5:
            continue
        idx_cell = cells[0].replace("#", "").strip()
        if not idx_cell.isdigit():
            continue

        if repo_key == "ai":
            # | # | [**日本語**](url)<br>*English* | 要点 | インパクト根拠 | 公開日 / 掲載誌 | リンク |
            title_cell = cells[1]
            url = _extract_first_url(title_cell) or _extract_first_url(cells[-1])
            parts = re.split(r"<br\s*/?>", title_cell)
            title_ja = _clean_md(parts[0]) if parts else ""
            title_en = _clean_md(parts[1]) if len(parts) > 1 else title_ja
            summary = _clean_md(cells[2])
            score = _extract_score(cells[3])
            pub_venue = _clean_md(cells[4])
            pub_m = re.search(r"(\d{4}-\d{2}-\d{2})", pub_venue)
            pub_date = pub_m.group(1) if pub_m else ""
            venue = re.sub(r"\d{4}-\d{2}-\d{2}\s*/?\s*", "", pub_venue).strip() or "arXiv"
            records.append(
                PaperRecord(
                    title=title_en or title_ja,
                    title_ja=title_ja,
                    url=url,
                    venue=venue,
                    pub_date=pub_date,
                    score=score,
                    summary=summary[:260],
                    category=current_section,
                    source_repos={repo_key},
                    report_dates={report_date},
                )
            )
        else:
            # XAFS / 無機化学テーブル:
            # | # | タイトル | メタ1 | メタ2 | **score** (Venue / YYYY-MM-DD) | リンク |
            title = _clean_md(cells[1])
            meta_str = " / ".join(c for c in (_clean_md(cells[2]), _clean_md(cells[3])) if c and c != "-")
            score_cell = cells[4]
            score = _extract_score(score_cell)
            url = _extract_first_url(cells[-1])
            pub_m = re.search(r"(\d{4}-\d{2}-\d{2})", score_cell)
            pub_date = pub_m.group(1) if pub_m else ""
            venue_m = re.search(r"\(([^/)]+)", score_cell)
            venue = venue_m.group(1).strip() if venue_m else ""
            records.append(
                PaperRecord(
                    title=title,
                    title_ja="",
                    url=url,
                    venue=venue,
                    pub_date=pub_date,
                    score=score,
                    summary=meta_str[:260],
                    category=current_section,
                    source_repos={repo_key},
                    report_dates={report_date},
                )
            )

    return records


def normalize_paper_key(p: PaperRecord) -> str:
    if p.url and "doi.org/" in p.url:
        return "doi:" + p.url.split("doi.org/", 1)[1].lower().strip("/")
    if p.url and "arxiv.org/" in p.url:
        m = re.search(r"(\d{4}\.\d{4,5})", p.url)
        if m:
            return "arxiv:" + m.group(1)
    norm = re.sub(r"[^a-z0-9\u3040-\u30ff\u4e00-\u9fff]+", "", p.title.lower())
    return "title:" + norm[:80]


def merge_and_score_papers(records: list[PaperRecord]) -> list[PaperRecord]:
    from difflib import SequenceMatcher
    import unicodedata

    def _extract_keys(rec: PaperRecord) -> tuple[str, str, str, str]:
        url = (rec.url or "").strip()
        doi = ""
        if "doi.org/" in url.lower():
            doi = url.lower().split("doi.org/", 1)[1].split("?", 1)[0].strip("/")
        arxiv = ""
        if "arxiv.org/" in url.lower():
            m = re.search(r"(\d{4}\.\d{4,5})", url)
            if m:
                arxiv = m.group(1)
        norm_url = url.split("?", 1)[0].rstrip("/").lower()
        norm_title = re.sub(
            r"[^a-z0-9\u3040-\u30ff\u4e00-\u9fff]+",
            "",
            unicodedata.normalize("NFKC", rec.title or rec.title_ja or "").lower(),
        )[:100]
        return doi, arxiv, norm_url, norm_title

    merged_list: list[PaperRecord] = []
    by_doi: dict[str, PaperRecord] = {}
    by_arxiv: dict[str, PaperRecord] = {}
    by_url: dict[str, PaperRecord] = {}
    by_title: dict[str, PaperRecord] = {}
    title_entries: list[tuple[str, PaperRecord]] = []

    for rec in records:
        doi, arxiv, norm_url, norm_title = _extract_keys(rec)
        existing: PaperRecord | None = None
        if doi and doi in by_doi:
            existing = by_doi[doi]
        elif arxiv and arxiv in by_arxiv:
            existing = by_arxiv[arxiv]
        elif norm_url and norm_url in by_url:
            existing = by_url[norm_url]
        elif norm_title and norm_title in by_title:
            existing = by_title[norm_title]
        elif norm_title and len(norm_title) >= 18:
            for prev_t, prev_rec in title_entries:
                if abs(len(norm_title) - len(prev_t)) <= max(8, int(max(len(norm_title), len(prev_t)) * 0.2)):
                    if SequenceMatcher(None, norm_title, prev_t).ratio() >= 0.86:
                        existing = prev_rec
                        break

        if existing is None:
            merged_list.append(rec)
            if doi:
                by_doi[doi] = rec
            if arxiv:
                by_arxiv[arxiv] = rec
            if norm_url:
                by_url[norm_url] = rec
            if norm_title:
                by_title[norm_title] = rec
                title_entries.append((norm_title, rec))
        else:
            existing.source_repos.update(rec.source_repos)
            existing.report_dates.update(rec.report_dates)
            existing.score = max(existing.score, rec.score)
            if not existing.title_ja and rec.title_ja:
                existing.title_ja = rec.title_ja
            if len(rec.summary) > len(existing.summary):
                existing.summary = rec.summary
            if not existing.venue and rec.venue:
                existing.venue = rec.venue
            if not existing.url and rec.url:
                existing.url = rec.url
            if doi and doi not in by_doi:
                by_doi[doi] = existing
            if arxiv and arxiv not in by_arxiv:
                by_arxiv[arxiv] = existing
            if norm_url and norm_url not in by_url:
                by_url[norm_url] = existing

    result: list[PaperRecord] = []
    for p in merged_list:
        blob = f"{p.title} {p.title_ja} {p.summary}"
        axes: list[str] = []
        for axis_name, pat in AXIS_PATTERNS.items():
            if pat.search(blob):
                axes.append(axis_name)
        p.axes = axes
        if "xafs" in p.source_repos or "inorg" in p.source_repos:
            if CHEMISTRY_AXIS not in p.axes:
                p.axes.insert(0, CHEMISTRY_AXIS)
        if "ai" in p.source_repos:
            if AI_AXIS not in p.axes:
                p.axes.append(AI_AXIS)

        bonus = 0.0
        if p.is_crossover:
            bonus += 25.0
        if len(p.source_repos) >= 2:
            bonus += 15.0
        p.weekly_score = round(p.score + bonus, 1)
        result.append(p)

    result.sort(key=lambda p: (p.is_crossover, p.weekly_score, p.score), reverse=True)
    return result


def collect_weekly_papers(
    end_date: dt.date,
    days: int = 7,
    local_root: Path | None = None,
) -> tuple[list[PaperRecord], dict[str, int], list[str]]:
    raw_records: list[PaperRecord] = []
    files_loaded: dict[str, int] = {k: 0 for k, _, _ in SOURCE_REPOS}
    notes: list[str] = []

    target_dates = [end_date - dt.timedelta(days=offset) for offset in range(days)]

    for repo_key, repo_slug, _ in SOURCE_REPOS:
        repo_name = repo_slug.split("/", 1)[1]
        loaded_for_repo = 0
        for d in target_dates:
            ds = d.isoformat()
            md_text: str | None = None
            if local_root is not None:
                local_file = local_root / repo_name / "reports" / f"{ds}.md"
                if local_file.exists():
                    md_text = local_file.read_text(encoding="utf-8")
            if md_text is None:
                try:
                    md_text = _fetch_repo_file(repo_slug, f"reports/{ds}.md")
                except Exception as exc:  # noqa: BLE001
                    notes.append(f"{repo_slug} ({ds}): {exc}")
            if md_text:
                raw_records.extend(parse_report_markdown(md_text, repo_key, ds))
                loaded_for_repo += 1

        # 対象期間に日次ファイルが0件だった場合のみ latest.md を補完確認
        if loaded_for_repo == 0:
            latest_md: str | None = None
            if local_root is not None:
                lf = local_root / repo_name / "reports" / "latest.md"
                if lf.exists():
                    latest_md = lf.read_text(encoding="utf-8")
            if latest_md is None:
                try:
                    latest_md = _fetch_repo_file(repo_slug, "reports/latest.md")
                except Exception as exc:  # noqa: BLE001
                    notes.append(f"{repo_slug} (latest): {exc}")
            if latest_md:
                raw_records.extend(
                    parse_report_markdown(latest_md, repo_key, end_date.isoformat())
                )
                loaded_for_repo = 1
        files_loaded[repo_key] = loaded_for_repo

    return merge_and_score_papers(raw_records), files_loaded, notes


def compute_trend_counts(papers: list[PaperRecord]) -> list[tuple[str, int]]:
    counts: list[tuple[str, int]] = []
    for label, pattern in TREND_KEYWORDS:
        rx = re.compile(pattern, re.IGNORECASE)
        cnt = sum(
            1
            for p in papers
            if rx.search(f"{p.title} {p.title_ja} {p.summary} {p.category}")
        )
        if cnt > 0:
            counts.append((label, cnt))
    counts.sort(key=lambda x: x[1], reverse=True)
    return counts


def repo_badges(repos: set[str]) -> str:
    label_map = {k: lbl for k, _, lbl in SOURCE_REPOS}
    return " / ".join(label_map[k] for k in ("ai", "xafs", "inorg") if k in repos)


def render_markdown(
    end_date: dt.date,
    days: int,
    generated_at: dt.datetime,
    papers: list[PaperRecord],
    files_loaded: dict[str, int],
    notes: list[str],
) -> str:
    start_date = end_date - dt.timedelta(days=days - 1)
    iso_year, iso_week, _ = end_date.isocalendar()
    crossovers = [p for p in papers if p.is_crossover]

    ai_cnt = sum(1 for p in papers if "ai" in p.source_repos)
    xafs_cnt = sum(1 for p in papers if "xafs" in p.source_repos)
    inorg_cnt = sum(1 for p in papers if "inorg" in p.source_repos)

    venue_counter = Counter(p.venue for p in papers if p.venue and p.venue != "-")
    top_venues = ", ".join(f"{v} ({c})" for v, c in venue_counter.most_common(5)) or "--"

    lines: list[str] = [
        f"# 🧬 週次研究論文ダイジェスト（化学 × AI 交差点）｜{iso_year}-W{iso_week:02d}（{start_date.isoformat()} 〜 {end_date.isoformat()}）",
        "",
        f"- 作成時刻（JST）: {generated_at.strftime('%Y-%m-%d %H:%M JST')}",
        f"- 集計ユニーク論文数: **{len(papers)}本**（🤖 AI: {ai_cnt}本［{files_loaded.get('ai', 0)}日分］ / 🔬 XAFS: {xafs_cnt}本［{files_loaded.get('xafs', 0)}日分］ / 🧪 無機化学: {inorg_cnt}本［{files_loaded.get('inorg', 0)}日分］）",
        f"- 🔀 **化学 × AI 交差点（AI for Chemistry）論文**: **{len(crossovers)}本**",
        f"- 主要掲載誌 TOP 5: {top_venues}",
    ]

    # 1. 今週の必読 TOP 5
    lines.extend(["", "## 🏆 今週の必読 TOP 5（化学 × AI 交差点・統合インパクト優先）", ""])
    if papers:
        lines.append("| 順位 | 出典 | 交差点タグ | タイトル | 掲載誌 / 公開日 | 週次スコア | リンク |")
        lines.append("| ---: | :--- | :--- | :--- | :--- | ---: | :---: |")
        for idx, p in enumerate(papers[:5], 1):
            disp_title = (
                f"**{p.title_ja}**<br>*{p.title}*" if p.title_ja and p.title_ja != p.title else f"**{p.title}**"
            )
            axes_s = " × ".join(p.axes) if p.axes else "--"
            link_s = f"[Paper]({p.url})" if p.url else "--"
            lines.append(
                f"| {idx} | {repo_badges(p.source_repos)} | {axes_s} | {disp_title.replace('|', '｜')} | {p.venue or '--'} / {p.pub_date or '--'} | **{p.weekly_score:.1f}** | {link_s} |"
            )
    else:
        lines.append("対象期間の論文が見つかりませんでした。")

    # 2. 化学 × AI 交差点（AI for Chemistry）注目論文
    lines.extend(["", f"## 🔀 化学 × AI 交差点（AI for Chemistry）注目論文（上位15本 / 計{len(crossovers)}本）", ""])
    if crossovers:
        lines.append("| # | 交差点軸 | 出典 | タイトル | 掲載誌 | 週次スコア | リンク |")
        lines.append("| ---: | :--- | :--- | :--- | :--- | ---: | :---: |")
        for idx, p in enumerate(crossovers[:15], 1):
            disp_title = p.title_ja if p.title_ja else p.title
            link_s = f"[Paper]({p.url})" if p.url else "--"
            lines.append(
                f"| {idx} | {' × '.join(p.axes)} | {repo_badges(p.source_repos)} | {disp_title.replace('|', '｜')} | {p.venue or '--'} | **{p.weekly_score:.1f}** | {link_s} |"
            )
    else:
        lines.append("今週の化学 × AI 交差点該当論文はありませんでした。")

    # 3. 注目キーワード・手法トレンド
    trends = compute_trend_counts(papers)
    lines.extend(["", "## 📈 今週の頻出キーワード・注目手法トレンド", ""])
    if trends:
        lines.append("| トピック / 手法 | 出現論文数 | 構成比 |")
        lines.append("| :--- | ---: | ---: |")
        denom = max(1, len(papers))
        for lbl, cnt in trends[:10]:
            lines.append(f"| {lbl} | **{cnt}本** | {cnt * 100.0 / denom:.1f}% |")

    # 4. 分野別 TOP 5 ハイライト
    lines.extend(["", "## 📂 分野別 週次 TOP 5 ハイライト"])
    for repo_key, _, repo_label in SOURCE_REPOS:
        sub = sorted(
            [p for p in papers if repo_key in p.source_repos],
            key=lambda p: p.score,
            reverse=True,
        )[:5]
        if not sub:
            continue
        lines.extend(["", f"### {repo_label}（TOP {len(sub)}）", ""])
        lines.append("| # | タイトル | 掲載誌 / 日付 | 元スコア | リンク |")
        lines.append("| ---: | :--- | :--- | ---: | :---: |")
        for idx, p in enumerate(sub, 1):
            disp_title = f"{p.title_ja} / {p.title}" if p.title_ja and p.title_ja != p.title else p.title
            link_s = f"[Paper]({p.url})" if p.url else "--"
            lines.append(
                f"| {idx} | {disp_title.replace('|', '｜')} | {p.venue or '--'} ({p.pub_date or '--'}) | **{p.score:.1f}** | {link_s} |"
            )

    if notes:
        lines.extend(["", "## ⚠️ 収集時メモ", ""])
        for n in notes:
            lines.append(f"- {n}")

    lines.append("")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="3研究リポジトリ横断 週次論文ダイジェスト")
    parser.add_argument("--date", help="集計基準日（YYYY-MM-DD, JST）")
    parser.add_argument("--days", type=int, default=7, help="遡り日数（デフォルト: 7）")
    parser.add_argument("--local-root", type=Path, help="ローカルのリポジトリ親ディレクトリ（任意）")
    parser.add_argument("--output", help="Markdown出力先パス")
    parser.add_argument("--output-json", help="JSON出力先パス")
    parser.add_argument("--reports-dir", help="週次履歴保存ディレクトリ（reports/）")
    parser.add_argument("--github-summary", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    now_jst = dt.datetime.now(JST)
    end_date = dt.date.fromisoformat(args.date) if args.date else now_jst.date()
    iso_year, iso_week, _ = end_date.isocalendar()

    papers, files_loaded, notes = collect_weekly_papers(
        end_date=end_date, days=args.days, local_root=args.local_root
    )
    md = render_markdown(end_date, args.days, now_jst, papers, files_loaded, notes)
    payload = {
        "week": f"{iso_year}-W{iso_week:02d}",
        "end_date": end_date.isoformat(),
        "days": args.days,
        "generated_at_jst": now_jst.isoformat(),
        "total_unique_papers": len(papers),
        "crossover_count": sum(1 for p in papers if p.is_crossover),
        "files_loaded": files_loaded,
        "top_papers": [
            {
                "title": p.title,
                "title_ja": p.title_ja,
                "url": p.url,
                "venue": p.venue,
                "pub_date": p.pub_date,
                "score": p.score,
                "weekly_score": p.weekly_score,
                "source_repos": sorted(p.source_repos),
                "axes": p.axes,
                "is_crossover": p.is_crossover,
                "summary": p.summary,
            }
            for p in papers[:30]
        ],
        "trends": [{"topic": t, "count": c} for t, c in compute_trend_counts(papers)],
        "notes": notes,
    }

    sys.stdout.write(md)

    if args.output:
        p = Path(args.output)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(md, encoding="utf-8")
    if args.output_json:
        p = Path(args.output_json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.reports_dir:
        rdir = Path(args.reports_dir)
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / f"{iso_year}-W{iso_week:02d}.md").write_text(md, encoding="utf-8")
        (rdir / "latest.md").write_text(md, encoding="utf-8")
    if args.github_summary:
        summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_path:
            with open(summary_path, "a", encoding="utf-8") as fh:
                fh.write(md + "\n")

    return 0 if papers else 1


if __name__ == "__main__":
    raise SystemExit(main())
