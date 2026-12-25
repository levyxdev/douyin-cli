# douyin-cli

A read-only reader and downloader for public Douyin posts, driven by an agent on the user's behalf.

## Language

**Post**:
One Douyin publication, either a video, an image gallery or an **Article**, identified by its **Post ID**.
_Avoid_: aweme, work, 作品 (in prose; `aweme` stays only where Douyin's own field names use it)

**Article**:
A **Post** that is a titled piece of writing, possibly with pictures, rather than a video or a gallery (抖音文章).
_Avoid_: note (Douyin's `/note/` URLs are galleries), long post, 长文

**Post ID**:
The 19-digit number Douyin uses to identify a **Post**.
_Avoid_: aweme_id, video id

**Share Text**:
The text a user copies from the Douyin app's share sheet: a caption, hashtags and a `v.douyin.com` short link that leads to a **Post**.
_Avoid_: share link, share code

**Media**:
What a **Post** is made of, free of Douyin's watermark: the video file, the gallery images, or an **Article**'s text and pictures.
_Avoid_: asset, play address

**Comment**:
A top-level reply under a **Post**, written by another Douyin user.

**Signed-in User**:
The Douyin user whose **Session** is active in the **Profile**.

**Likes**:
The public **Posts** the **Signed-in User** has liked.
_Avoid_: like count (the number of likes a **Post** has received)

**Favorites**:
The public **Posts** the **Signed-in User** has saved on Douyin.

**Favorites Folder**:
A group of **Favorites** the **Signed-in User** organizes together on Douyin (收藏夹). Its total is the item count Douyin reports for the whole folder.

**Folder ID**:
The number Douyin assigns to identify a **Favorites Folder** independently of its name.

**My Recommendations**:
The public **Posts** the **Signed-in User** has recommended to others on Douyin (我的推荐).
_Avoid_: Recommended Feed (the Posts Douyin suggests to the user on the home page)

**My Posts**:
The public **Posts** published by the **Signed-in User**.

**Native Batch**:
The group of entries Douyin returns together when a list of **Posts**, **Comments** or **Favorites Folders** loads or advances. Douyin determines the size and order of each group.
_Avoid_: fixed-size page

**Load**:
One opening of a Douyin page, or one scroll for a further **Native Batch**. A batch Douyin had already sent is not another Load.
_Avoid_: request (a page makes many), read (a command)

**Download Selection**:
The public **Posts** chosen for download from one or more **Native Batches** of an account list. A selection can include all eligible **Posts** in those batches or just the ones identified by specific **Post IDs**.

**Profile**:
The dedicated browser profile douyin-cli reads Douyin through, holding the user's **Session**; separate from the user's everyday browser.
_Avoid_: browser data, user data dir, cookie jar

**Session**:
The user's signed-in Douyin state held in the **Profile**.
_Avoid_: cookie, login state, auth

**Login**:
The step where the user signs in to Douyin on the **Profile**, either in its window or by scanning, with the Douyin app, a QR code the **Profile** shows; it creates or renews the **Session**.
_Avoid_: cookie import, cookie-init, QR login (scanning is one way to Login, not a separate thing)

**Verification**:
A challenge Douyin shows instead of a **Post** (the 验证码中间页) or partway through a **Login** (身份验证); only the user completes it, never douyin-cli on its own.
_Avoid_: captcha bypass, risk-control page
