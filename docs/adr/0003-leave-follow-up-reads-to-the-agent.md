# Let the agent decide when to fetch more data

Douyin can return enough information to identify a Post while omitting its Media or an Article’s text. The CLI returns the available data and reports gaps or errors alongside the affected items, even with `--full`. The agent decides whether to request a separate read or download, so listing a page never silently opens a detail page for each incomplete Post.
