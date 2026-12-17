from app.errors import ApiError
from app.modules.auth.notice_format import details
from app.modules.files.storage import FILE_LIBRARY_LOCK

GB = 1024**3
STEP = 100 * GB
CAPACITY_SQL = """
    SELECT COALESCE((policy->>'file_capacity_gb')::bigint * 1073741824, %s::bigint)
    FROM platform_settings WHERE singleton
"""


async def capacity(connection, settings):
    return (await (await connection.execute(CAPACITY_SQL, (settings.file_capacity_bytes,))).fetchone())[0]


async def validate_capacity(connection, limit):
    if not limit:
        return
    await connection.execute("SELECT pg_advisory_xact_lock(%s)", (FILE_LIBRARY_LOCK,))
    used = await (await connection.execute("""
        SELECT (SELECT coalesce(sum(byte_size),0) FROM file_blobs) +
               (SELECT coalesce(sum(declared_byte_size),0) FROM file_upload_sessions
                WHERE expires_at>now() AND status IN ('pending','uploaded','verifying','ready'))
    """)).fetchone()
    if used[0] > limit:
        raise ApiError(409, "FILE_CAPACITY_TOO_LOW", "上限不能低于已使用与上传预留容量之和。")


async def notify_growth(connection, previous, current):
    from app.modules.auth.notice_delivery import emit

    for step in range(previous // STEP + 1, current // STEP + 1):
        await emit(connection, f"file-growth:{step}", "alert", f"文件库已达到 {step * 100} GB",
                   details("文件库 / 存储容量", f"存储量跨过 {step * 100} GB 提醒线，每增长 100 GB 提醒一次。",
                           "这是用量提醒，不代表已达到管理员设置的容量上限。",
                           "在文件库 → 查看额度核对使用量、容量上限及对象存储费用。",
                           ("变更前", f"{previous / GB:.2f} GB"), ("当前存储量", f"{current / GB:.2f} GB")))
