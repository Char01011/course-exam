import hashlib
import hmac
import mimetypes
import secrets
from io import BytesIO
from zipfile import ZipFile

# Excel uses a private MimeTypes instance. Built-in mappings suffice on managed
# Windows desktops where reading additional registry mappings is restricted.
try:
    mimetypes.init()
except PermissionError:
    pass

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

import service

HEADERS = ("班级", "姓名", "账号", "密码")


def template():
    book = Workbook()
    sheet = book.active
    sheet.title = "学生名单"
    sheet.append(HEADERS)
    sheet.freeze_panes = "A2"
    for col in "ABCD":
        sheet.column_dimensions[col].width = 24
        sheet.column_dimensions[col].number_format = "@"
        sheet[col+"1"].font = Font(bold=True)
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def password_digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def verify(account, password):
    with service.connection() as db:
        row = db.execute("SELECT salt,digest FROM student_credentials WHERE account=%s", (account,)).fetchone()
    return bool(row and hmac.compare_digest(row["digest"], password_digest(password,row["salt"])))


def read_rows(content):
    stream = BytesIO(content)
    with ZipFile(stream) as archive:
        if sum(item.file_size for item in archive.infolist()) > 24*1024*1024:
            raise ValueError("工作簿过大，请分批导入。")
    stream.seek(0)
    book = load_workbook(stream, read_only=True, keep_links=False)
    try:
        sheet = book.worksheets[0]
        sheet.reset_dimensions()
        records = sheet.iter_rows()
        headers = [str(cell.value).strip() for cell in next(records, ())]
        if any(headers.count(h)!=1 for h in HEADERS):
            raise ValueError("第一行须包含班级、姓名、账号、密码四个唯一表头。")
        indexes = [headers.index(h) for h in HEADERS]
        result = []
        seen = set()
        for number, cells in enumerate(records, 2):
            if not any(c.value is not None for c in cells):
                continue
            values = []
            for header, i in zip(HEADERS, indexes):
                cell = cells[i] if i<len(cells) else None
                if not cell or cell.data_type not in ("s","inlineStr","n") or cell.value is None:
                    raise ValueError(f"第 {number} 行「{header}」为空或格式有误。")
                if header in ("账号","密码") and not isinstance(cell.value,str):
                    raise ValueError(f"第 {number} 行「{header}」请以文本填写，避免丢失前导零。")
                value = str(cell.value)
                if header != "密码":
                    value = value.strip()
                if not value.strip() or len(value)>128:
                    raise ValueError(f"第 {number} 行「{header}」须为 1 至 128 个字符。")
                values.append(value)
            group,name,account,password = values
            if account=="teacher" or account in seen:
                raise ValueError(f"第 {number} 行账号「{account}」重复或已保留。")
            seen.add(account)
            result.append((number,group,name,account,password))
            if len(result)>500:
                raise ValueError("每次最多导入 500 名学生。")
        if not result:
            raise ValueError("表中没有学生数据。")
        return result
    finally:
        book.close()


def import_sheet(content,owner="teacher"):
    try:
        rows = read_rows(content)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("无法读取工作簿，请使用未加密的 .xlsx 文件。") from exc
    credentials = []
    for _,_,_,account,password in rows:
        salt = secrets.token_bytes(16)
        credentials.append((account,salt,password_digest(password,salt)))
    with service.connection() as db:
        for number,group,name,account,_ in rows:
            if db.execute("SELECT 1 FROM identities WHERE account=%s",(account,)).fetchone():
                raise ValueError(f"第 {number} 行账号「{account}」已存在，本次未导入。")
            db.execute("INSERT INTO classes(name) VALUES(%s) ON CONFLICT (name) DO NOTHING",(group,))
            db.execute("INSERT INTO students(account,name,class_name) VALUES(%s,%s,%s)",(account,name,group))
            cid=service.classroom(db,owner,group)
            db.execute("INSERT INTO memberships VALUES(%s,%s)",(cid,account))
            db.execute("INSERT INTO identities(account,name,role) VALUES(%s,%s,'student')",(account,name))
        with db.cursor() as cur:
            cur.executemany("INSERT INTO student_credentials VALUES(%s,%s,%s)", credentials)
            cur.executemany("UPDATE identities SET salt=%s,digest=%s WHERE account=%s", [(salt,digest,a) for a,salt,digest in credentials])
    return {"count":len(rows),"classes":len({group for _,group,_,_,_ in rows})}
