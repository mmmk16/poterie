"""記録の置き場を 2 つに分ける。ふつうのチャットはディスク、シークレットはメモリ。

Store と同じ関数を持ち、チャットの番号で振り分ける。使う側は、1 つの置き場として扱える。
"""

from poterie.config import DEFAULT_PROJECT_ID
from poterie.store import DONE, Store

# シークレットのチャットの最初の番号。ディスクの連番を使わないので、作った跡もディスクに残らない。
SECRET_FIRST_ID = 1_000_000_001


def _routed(name: str):
    """チャットの番号を最初の引数に取る Store の関数を、置き場を選んで呼ぶ関数にする。"""

    def call(self, chat_id: int, *args, **kwargs):
        return getattr(self._of(chat_id), name)(chat_id, *args, **kwargs)

    call.__name__ = name
    call.__doc__ = getattr(Store, name).__doc__
    return call


class Records:
    """ディスクの置き場（saved）と、メモリ上の置き場（secret）をまとめたもの。"""

    def __init__(self, saved: Store, secret: Store):
        self._saved = saved
        self._secret = secret

    def create_chat(
        self,
        title: str,
        state: str = DONE,
        secret: bool = False,
        project_id: str = DEFAULT_PROJECT_ID,
    ) -> int:
        """チャットを作り、その id を返す。secret なら、ディスクには何も書かない。"""
        return (self._secret if secret else self._saved).create_chat(title, state, project_id)

    def list_chats(self, project_id: str | None = None) -> list[dict]:
        """両方のチャットを合わせ、新しく作ったものから順に返す。project_id を渡すと、そのプロジェクトのものだけ。"""
        chats = self._saved.list_chats(project_id) + self._secret.list_chats(project_id)
        return sorted(chats, key=lambda chat: chat["created_at"], reverse=True)

    def interrupt_working(self) -> int:
        """「作業中」のチャットをすべて「中断」にし、その数を返す。"""
        return self._saved.interrupt_working() + self._secret.interrupt_working()

    def delete_chats_of(self, project_id: str) -> int:
        """そのプロジェクトのチャットを、状態によらず記録ごと消し、その数を返す。"""
        return self._saved.delete_chats_of(project_id) + self._secret.delete_chats_of(project_id)

    get_chat = _routed("get_chat")
    set_state = _routed("set_state")
    set_context_used = _routed("set_context_used")
    set_trim = _routed("set_trim")
    trim = _routed("trim")
    begin_work = _routed("begin_work")
    delete_chat = _routed("delete_chat")
    add_message = _routed("add_message")
    messages = _routed("messages")
    add_operation = _routed("add_operation")
    operations = _routed("operations")

    def _of(self, chat_id: int) -> Store:
        return self._secret if chat_id >= SECRET_FIRST_ID else self._saved
