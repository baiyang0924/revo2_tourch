# 安卓版发布约定

每次交付手机端功能修改，都要递增 `app/build.gradle` 的 versionCode 和 versionName，记录变更，运行安卓测试，使用已有发布签名构建 APK，并将源码推送至 `baiyang0924/revo2_tourch`。使用 `tools/publish_release.py` 将 APK 发布到同一提交的 GitHub 正式 Release，核对远端提交、公开下载地址和 SHA-256 后再交付。

标签采用 `android-v主.次.补丁`，附件名采用 `Revo2-HandStudio-主.次.补丁.apk`。手机通过 GitHub 正式发布列表检查更新。签名材料、连接配置和用户数据保留在本地。
