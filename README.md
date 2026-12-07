# 课程考试管理系统

本地使用现有构建时，在项目根目录运行 `.\Restart-Course.cmd`，浏览器打开 http://127.0.0.1:8010/ 。

登录页可以注册教师或学生账号。教师在「我的班级」创建班级并分享邀请码，学生凭码入班。教师发布任务时选择自己的班级。

后端使用 **PostgreSQL**（通过环境变量 `DATABASE_URL` 指定连接串）。「体验教师端」「体验学生端」使用独立的共享演示数据库（默认是主库名加 `_visitor`）。正式注册账号及数据保存在主数据库。旧作业和名单归原教师账号管理。账号列表默认关闭，如需在本机调试，启动前在 PowerShell 设置 `$env:COURSE_DEMO_PICKER="1"`。

备份正式数据库（需安装 PostgreSQL 客户端工具 `pg_dump`，或使用 Neon 等托管服务自带的备份功能）：

```powershell
.\.venv\Scripts\python.exe .\backup_course.py
```

备份文件路径会输出到终端。以下是分别运行前后端的开发方式。

## 启动后端
先设置数据库连接（本地 PostgreSQL 或 Neon 等托管服务）：
```powershell
$env:DATABASE_URL = "postgres://postgres:postgres@localhost:5432/course"
```
然后：
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

## 启动前端
```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```
打开 http://127.0.0.1:5173 。前端通过 Vite 将 /api 请求转给后端。正式检查前端类型和打包使用 npm.cmd run build。

## 本机演示账号
|角色|账号|密码|
|---|---|---|
|教师|teacher|teach-demo|
|学生|lin|lin-demo|
|学生|xu|xu-demo|
|学生|chen|chen-demo|
|学生|wang|wang-demo|
|学生|zhou|zhou-demo|
|学生|li|li-demo|
|学生|sun|sun-demo|
|学生|wu|wu-demo|

## 混合题型与逐题答疑演示

首次启动后端时会自动创建表结构，并加入《网络基础练习 · 混合题型示例》。示例共 30 分，包含拓扑图片单选、判断、多选和简答各一题。

1. 以教师身份打开示例查看题干、图片与客观题答案。也可在「布置作业」中添加题目和选项，选择正确答案后发布。
2. 使用学生账号打开作业。简答题可填写文字、提交多个附件或同时使用两种方式。单个文件最大 8 MB。
3. 在任意题目下展开「个人笔记与答疑」，保存笔记、发送提问，或点击「收藏进错题本」。在「我的错题本」中可复习题目和移除收藏。
4. 教师选择对应作业，在「本次作业答疑区」选择学生、展开题目并回复。学生点击「刷新消息」查看回复。
5. 客观题提交后自动判分，多选题须完全选对。教师查看简答和附件后保存评分，即可查看整份作业成绩。

## 演示路径
1. 教师发布一次作业，添加两道各 10 分的题目。
2. 依次切换两名学生账号提交答案。每人每次作业限交一份。
3. 教师逐题评分。例如第一名学生得 8、6 分，第二名得 10、4 分。
4. 教师端应显示班级均分 14 分、及格率 100%，两道题平均得分率分别为 90%、50%。
5. 学生重新登录，查看自己的答案、分数和班级均分。重复发布和评分即可比较历次成绩。未评分记录不计入统计，零分计入。
6. 记录发布、提交、批改、成绩查询和分析页面截图，供说明书使用。

数据保存在 `DATABASE_URL` 指定的 PostgreSQL 数据库中，服务重启后保留。登录会话随服务重启失效。预设账号用于本机演示。
