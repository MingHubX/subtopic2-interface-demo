# GitHub 协作入门

你们各自在自己的电脑上编辑和运行项目，通过同一个 GitHub 私有仓库交换修改。GitHub 记录项目版本；把代码上传到仓库后，演示服务仍需在各自电脑启动。

这份整理副本以后作为共同维护目录，原演示目录保留。第一次上传后，请持续在这份目录工作；对方从同一个仓库下载项目，避免另建一套互不相通的项目文件。

## 1. 把整理版加入 GitHub Desktop

1. 安装并打开 [GitHub Desktop](https://desktop.github.com/)，登录你自己的 GitHub 账号。
2. 点击 **File > Add Local Repository…**。
3. 选择本项目最外层的 **`subtopic2-interface-demo` 文件夹**。它直接包含 `README.md`、`server.py`、`data/`、`docs/` 等文件，不要选外面的 `github_upload`，也不要选某个内部文件夹。
4. 点击 **Add Repository**。整理版的本地版本记录将出现在 Desktop 中。
5. 查看 **Changes** 和 **History**。上传前确认变更列表没有密钥、真实数据或运行结果。

如果界面提示“这不是 Git 仓库”，先确认是否选错目录，以及是否使用了不含 `.git/` 的压缩包副本。不要在原始资料总目录里误建仓库。

## 2. 发布为私有仓库

1. 在 GitHub Desktop 中点击 **Publish repository**。
2. 仓库名称使用 **`subtopic2-interface-demo`**。
3. 保持 **Keep this code private** 勾选。
4. 确认发布到你的账号，再点击 **Publish repository**。

这一步成功后才算实际上传到 GitHub。整理文件、建立本地版本或生成压缩包，都不等于已经上传。

详细步骤可参考 [GitHub 官方：使用 GitHub Desktop 添加现有项目](https://docs.github.com/en/desktop/adding-and-cloning-repositories/adding-an-existing-project-to-github-using-github-desktop)。

## 3. 邀请对方加入

1. 点击 Desktop 中的 **View on GitHub**，打开刚发布的仓库。
2. 在仓库网页中进入 **Settings > Collaborators**。
3. 点击 **Add people**，输入对方的 GitHub 用户名，确认选中正确账号后发送邀请。
4. 对方接受邀请后，就能访问这份私有项目。

官方说明：[邀请协作者加入个人仓库](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/repository-access-and-collaboration/inviting-collaborators-to-a-personal-repository)。

## 4. 对方第一次下载项目

对方使用自己的 GitHub 账号登录 GitHub Desktop：

1. 点击 **File > Clone Repository…**。
2. 在列表里找到这个仓库；也可以切换到 **URL**，填写你发给他的仓库网址。
3. 选择自己电脑上的存放位置，点击 **Clone**。
4. 打开下载后的项目，按照 `README.md` 启动演示并运行检查。

两台电脑上的目录名称和位置可以不同，重要的是它们连接同一个 GitHub 仓库。Python 由各自电脑安装，运行结果也保存在各自电脑。

## 5. 每次开发怎么做

### 开始前：获取最新版本并创建分支

1. 先确认当前修改已经提交，或暂时保存。
2. 在 **Current Branch** 中切换到 `main`。
3. 点击 **Fetch origin** 检查更新；如出现 **Pull origin**，继续点击以获取对方已经上传的修改。
4. 通过 **Current Branch > New Branch** 创建自己的任务分支，例如 `feature/input-adapter`。
5. 在编辑器中打开项目，完成分工范围内的修改。

### 完成一部分：提交并上传

1. 按 `CONTRIBUTING.md` 运行相关检查。
2. 回到 Desktop，在 **Changes** 中查看准备提交的文件和修改内容。
3. 在 **Summary** 中用一句话说明修改，点击 **Commit to…**。
4. 点击 **Publish branch** 或 **Push origin**，把这个分支上传。

**Commit** 是在自己电脑上记录一个版本；**Push** 才把它上传到 GitHub。只点 Commit，对方还拿不到新版本。

### 双方检查：合并到共同版本

1. 在 Desktop 点击 **Create Pull Request**，到 GitHub 填写改动说明。
2. 确认目标分支为 `main`，来源为自己的任务分支。
3. 由另一人查看 **Files changed**、确认功能和检查结果。
4. 确认后在网页点击 **Merge pull request** 完成合并。
5. 双方回到 Desktop，切换 `main` 并执行 Fetch/Pull，取得合并后的共同版本。

Pull Request 可以理解为“把这项改动交给对方检查，并申请加入共同版本”。两个人都持续使用同一个仓库、按任务建立分支，就能共同维护同一项目。

## 6. 压缩包和网页上传怎么用

优先按上面的方式，将保留本地版本记录的项目文件夹加入 GitHub Desktop，再发布。

压缩包适合传递或备份文件，但压缩包通常不包含 `.git/` 版本记录：

- 如果把它作为新的本地项目交给 Desktop，需要先解压、创建本地 Git 仓库并完成首次提交，才能发布。
- 如果使用 GitHub 网页上传，应解压后上传项目文件和子文件夹；**不要只上传一个 ZIP**，否则仓库网页只会显示压缩包，无法正常逐文件协作。
- GitHub 网页上传不会替你应用本地 `.gitignore`。请使用已整理好的文件，避免把整个原始资料目录拖进去。
- 仓库建好后，对方应使用 Clone 获取项目，日常用 Fetch/Pull 和 Commit/Push 交换修改。
