# 鼓罐录包

所属领域：系统与存储  
子方向：畸形字节流对抗编解码 · 车队 CAN FD 录包

把车队总线上的灵活数据率帧收进正式录包册。长度码必须和载荷字节数一致，速率切换位不能中途改口，错误被动与脱离总线的帧进废帧匣，扩展标识要先在电控登记册里。同一序号的重传只加次数，不覆盖原先的载荷和时刻。册页与册脊同一事务落库。负载板按占用时间上色，越过门槛显示越阈。

骨架：一帧要么整笔写入正式册并留下册脊，要么整笔落入废帧匣。后续若要改写入方式，只能在整笔册脊同事务与影子册页升正之间择一，不能混用。

## 越阈口径（drumcan-14，选定甲路径，不再改口）

台架样本 DC-LOAD-14：任一通道负载率越过当班阈值时——

- 健康灯立刻熄灭（顶脊与总线负载页同步，任一通道越阈即灭）；
- 负载条只报越阈红，不报平稳绿；
- 该通道本该入册的帧被闸门拒写：正式录包册停止净增，整笔痕迹落 `reject_ledger`，经 `GET /api/loadboard/rejects` 与总线负载页「拒写痕迹」可查；
- 闸门判定与落库在同一个 `BEGIN IMMEDIATE` 事务里，两路洪峰并发也只会在写锁前串行，不会两边都写成正式净增；
- 重传只加次数不算净增，畸形帧照旧进废帧匣，这两条老规矩不归越阈闸门管。

不采用乙路径：过载流量不进废帧匣草稿，也没有降载确认后的晋升。

## 过载压测

```bash
python scripts/stress_overload.py --base http://127.0.0.1:15311 --threads 2 --each 40
```

核对正式册零净增、痕迹一笔不少、健康灯保持熄灭、拒写 p99 压在 300ms 预算内、进程零崩溃。

## 一键起

```bash
docker compose up -d --build
```

浏览器打开 http://127.0.0.1:15324 ，工号 `can01`，口令 `can01`。

库文件由环境变量 `DRUMCAN_DB` 指定，默认 `data/drumcan.sqlite`。容器里挂在 `/data/drumcan.sqlite`。

## 本机调试

```bash
pip install -r requirements.txt
set PYTHONPATH=backend
set DRUMCAN_DB=data/drumcan.sqlite
uvicorn drumcan.main:app --host 0.0.0.0 --port 15311
pytest
python scripts/count_loc.py
```

## 页面

登录、CAN 帧投喂、帧解码预览、正式录包册、废帧匣、总线负载板。

## 技术栈

FastAPI、Vue 3、SQLite。单服务容器，端口 15311。
