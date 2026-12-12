"""Initialize, activate or reset the platform's single administrator."""
import argparse
from getpass import GetPassWarning, getpass
from pathlib import Path
import sys
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db.schema import require_current_schema
from db.session import SessionLocal, engine
from services import authentication
from services.authentication import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, AuthError, initialize_admin, reset_admin


def activate(session_factory, current, password, confirmation):
    """Complete a local first login without exposing an HTTP bootstrap endpoint."""
    session, _, _ = authentication.login(
        session_factory, authentication.ADMIN, current, local=True, previous=None,
    )
    try:
        if not session.limited:
            raise AuthError(409, "AUTH_ALREADY_ACTIVATED", "已完成首次改密，请在网页修改密码。")
        issued = authentication.change_password(
            session_factory, session, current, password, confirmation, local=True,
        )
        session = issued[0]
    finally:
        authentication.logout(session_factory, session)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "activate", "reset"))
    args = parser.parse_args()
    try:
        require_current_schema(engine)
        if args.action == "init":
            if initialize_admin(SessionLocal):
                print("管理员已初始化。请在服务器本机首次登录并修改初始密码。")
            else:
                print("管理员已存在，现有密码未更改。")
        elif args.action == "activate":
            with warnings.catch_warnings():
                warnings.simplefilter("error", GetPassWarning)
                current = getpass("输入初始或临时密码：")
                password = getpass(
                    f"输入新密码（{MIN_PASSWORD_LENGTH} 至 {MAX_PASSWORD_LENGTH} 个字符，含大小写英文字母）："
                )
                confirmation = getpass("再次输入新密码：")
            activate(SessionLocal, current, password, confirmation)
            print("首次改密成功，请使用新密码在网页登录。")
        else:
            with warnings.catch_warnings():
                warnings.simplefilter("error", GetPassWarning)
                password = getpass(
                    f"输入临时密码（{MIN_PASSWORD_LENGTH} 至 {MAX_PASSWORD_LENGTH} 个字符，含大小写英文字母）："
                )
                confirmation = getpass("再次输入临时密码：")
            reset_admin(SessionLocal, password, confirmation)
            print("密码已重置，所有旧会话已撤销。请在服务器本机登录并改密。")
    except (EOFError, GetPassWarning, KeyboardInterrupt):
        print("请使用支持隐式输入的交互式终端。", file=sys.stderr)
        return 1
    except AuthError as error:
        print(error, file=sys.stderr)
        return 1
    except Exception as error:
        print(f"管理员操作失败（{type(error).__name__}），请检查数据库连接、权限和表结构。", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
