课题二 01/02/07 三平台真实样本包 v1

1. 先读取 input.json，包含平台来源版本、3条内容及统计口径说明。
2. input.schema.json是建议接口结构；field_status.json列出已有与待补字段。
3. assets/包含原视频、原图、提取音轨和抽帧。全部路径按本包根目录解析，不依赖原D盘目录。
4. processing/包含ASR和OCR；source_records/包含对应原始采集记录。
5. event_id、fact_anchor、stance当前为null，待双方明确口径；没有把关键词当作事件或把原文主张当作已核验事实。
6. ASR/OCR未人工校正。这里只交付01、02、07范围，未交付用户画像、网络、行为日志或热度时间序列。
7. 运行 python validate_package.py 验证字段类型、ID、路径、文件指纹。结构通过不等于所有业务必需字段已补齐。
