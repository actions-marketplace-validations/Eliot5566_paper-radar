# Launch plan

Working plan for the first public launch. Nothing here has been posted yet.

## Suggested date

**Tuesday 2027-01-12, 08:00–10:00 US Eastern (21:00–23:00 Taipei).** Late December is
a holiday lull on Hacker News and Reddit. Mid-January leaves three weeks for the
checklist and for the daily Bluesky posts to build a small history. Wednesday
2027-01-13 is the fallback.

## Checklist

Before launch week:

- [x] Release 0.4.0 on PyPI (2026-12-23): `paper-radar mcp`, `radar_week`, three agent skills
- [x] MCP Registry: `io.github.Eliot5566/paper-radar` 0.4.0, published by [publish-mcp.yml](../.github/workflows/publish-mcp.yml) on every `v*` tag
- [x] Repo About: description, website and topics (2026-12-23)
- [x] `npx skills add Eliot5566/paper-radar` finds the skills
- [ ] Install from scratch in Codex and in Claude Code with the commands in [mcp.md](mcp.md); ask the example questions, including "find related work for this abstract"
- [ ] Glama: sign in at glama.ai with the Eliot5566 GitHub account, find or add the server, and press **Claim**. [glama.json](../glama.json) names the maintainer. A listing there shows a quality score badge we can add to the README
- [ ] Smithery: it now lists local servers as MCPB bundles (`smithery mcp publish ./server.mcpb`), not from `smithery.yaml`. Skip unless a bundle build is added later
- [ ] Decide on awesome-list submissions (deferred in [next-steps.md](next-steps.md)): awesome-mcp-servers, awesome-claude-code, Codex skill lists
- [ ] Check that the Bluesky account has posted daily for at least a week, and the Friday weekly post went out (first one 2026-12-25 or 2027-01-01)
- [ ] Pin the Bluesky post below on the profile
- [ ] Rebuild the README GIF on a recent day: `python scripts/make_demo_gif.py`
- [ ] Triage the open issues so a visitor sees a maintained project

Launch day:

- [ ] Post Show HN (draft below), then stay on the thread for the first three hours
- [ ] Same day: r/MachineLearning `[P]` post, Bluesky and X thread with the GIF
- [ ] Chinese-language communities: PTT, Threads, and research-student groups, with a link to the 繁體中文 README
- [ ] Answer every issue and comment within 24 hours during launch week

After a week, record: stars per day, PyPI downloads (pypistats), MCP installs where a directory shows them, and external issues and pull requests.

## Show HN draft

**Title** (under 80 characters):

> Show HN: Paper Radar – ask your coding agent which new papers to read today

**Body:**

> About 1,500 papers reach arXiv every weekday, and I had stopped reading the listing. Keyword alerts missed papers that used other words, and running a chat model over everything every morning was slow and expensive.
>
> Paper Radar reads every new paper on arXiv, bioRxiv or PubMed and asks a model one yes/no question per interest you write in plain English. It keeps a probability, not generated prose, so every pick has a score and a reason. With a decision model such as TypeSafe's Jev, judging a day of arXiv costs about six cents.
>
> Three ways to use it:
>
> - In Codex or Claude Code, with no key: `codex mcp add paper-radar -- uvx --from paper-radar paper-radar mcp`, or `npx skills add Eliot5566/paper-radar` for the skills. Ask "what are today's must-read papers on LLM agents?", "find related work for this abstract", or "which of these links should our reading group present?" It reads seven public radars that run every weekday and searches arXiv and PubMed; your agent does the judging, and it never invents a paper.
> - Free daily and weekly pages with RSS for seven fields, no account.
> - Your own radar on GitHub Actions: fork, write your interests in radar.toml, add one API key (Claude, Gemini, Jev or OpenRouter), and get a daily page and feed.
>
> The part I'd most like feedback on is the screening benchmark. On twelve Cochrane reviews from CLEF TAR 2019, with the stopping rule chosen on the other eleven reviews each time, it found 98% of the studies reviewers included and saved 69% of the reading. The predictions I got wrong along the way are published too: https://eliot5566.github.io/paper-radar/try/leaderboard/
>
> Zero runtime dependencies, MIT licensed. Repo: https://github.com/Eliot5566/paper-radar

Notes for the thread: say early that the numbers are one run per model, link PREREGISTRATION.md when asked about overfitting, and say plainly that Claude's probabilities are not calibrated.

## X thread draft

Attach `docs/demo-agent.gif` to the first post.

1. About 1,500 papers hit arXiv every weekday. I built Paper Radar so my coding agent tells me which few to read, and why. Free, open source, no key: https://github.com/Eliot5566/paper-radar
2. In Codex or Claude Code: `npx skills add Eliot5566/paper-radar`, then ask "today's must-reads on LLM agents?", "related work for this abstract?" or "which of these 8 links should our reading group present?"
3. Every pick carries a score per interest you wrote in plain English ("introduces an agent benchmark: 97%"). No generated summaries to trust, nothing invented: the agent only cites papers the tools returned.
4. Checked against humans: on 4 Cochrane systematic reviews it had never seen, it kept 96.9% of the studies the reviewers included and cut 78% of the reading, for $0.60. The misses are published too.
5. Don't want an agent? Seven free daily and weekly feeds (AI, agents, efficiency, robotics, neuro, clinical AI, tech signal) with RSS: https://eliot5566.github.io/paper-radar/public/
6. MIT, zero dependencies, runs on GitHub Actions for about $0.06 a day for all of arXiv. Feedback and stars welcome.

## r/MachineLearning post draft

**Title:** [P] Paper Radar: reads every new arXiv paper and keeps the few that match plain-English interests (MCP server + agent skills, open source)

**Body:** the Show HN body above, minus the first-person opening, plus one line at the end: "Happy to share the per-review screening results or run it on a field you suggest."

## Bluesky pinned post

> Paper Radar reads every new paper in seven fields each weekday and keeps the few worth opening, with a score and a reason for each. Daily picks here, the best of the week on Fridays.
> Ask your coding agent instead: npx skills add Eliot5566/paper-radar
> https://github.com/Eliot5566/paper-radar

## 中文社群貼文（PTT、Threads、研究生群組）

> 每個工作日 arXiv 大約有 1,500 篇新論文。我做了一個開源工具 Paper Radar：它把每一篇都讀過，只留下符合你用白話寫的興趣的那幾篇，每篇都附分數和理由。
>
> 在 Codex 或 Claude Code 裡輸入 `npx skills add Eliot5566/paper-radar`，就能直接問「今天 LLM agents 有哪些必讀？」「幫這段摘要找相關研究」「讀書會這 8 篇該報哪兩篇？」不需要 API 金鑰。
>
> 不用 agent 也可以直接訂閱七個領域的每日與每週精選（含 RSS）：https://eliot5566.github.io/paper-radar/public/
>
> 實測：在 4 份沒見過的 Cochrane 系統性回顧上，保留了審查者納入研究的 96.9%，省下 78% 的閱讀量。
>
> 原始碼（MIT）與繁中說明：https://github.com/Eliot5566/paper-radar/blob/main/README.zh-TW.md

## Email subscriptions (open decision)

`weekly.xml` on each radar is ready to drive a weekly email. Two options:

- **Buttondown RSS-to-email:** a weekly digest from `weekly.xml`, sent from our own newsletter with a subscriber list we own. RSS-to-email needs Buttondown's paid Basic plan ([docs](https://docs.buttondown.com/rss-to-email)).
- **Reader-side services** such as Blogtrottr or Feedrabbit: free, nothing to run, but each reader signs up with a third party and we never see the list.
