import re
import unicodedata


TEMPLATE_VERSION = "2026-12-03"
NEW_FILENAMES = {
    "BM": {"interfaces": "1.统一服务台/1.2 接口信息.xlsx", "k8s": "8.资产配置管理/8.2 容器资产清单.xlsx"},
    "S": {"interfaces": "2.系统故障处理服务/2.4 接口信息.xlsx", "k8s": "5.资产配置管理/5.2 容器资产清单.xlsx"},
    "OS": {"accounts": "11.后台账号/11.1 XX系统-系统后台账号.xlsx"},
}


def account_filename(value):
    name = unicodedata.normalize("NFKC", str(value)).replace("\\", "/").rsplit("/", 1)[-1]
    return bool(re.fullmatch(r"11\.1\s*(?:主机账号清单|(?:[^/]+[-—－]\s*)?系统后台账号)\.xlsx", name, re.I))


def account_header(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))).rstrip("*").casefold()


def password_header(value):
    return account_header(value) in {"密码", "口令", "登录密码", "账号密码", "登录口令", "password", "passwd", "pwd"}
