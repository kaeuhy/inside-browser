import os
import re
import socket
import ssl
import platform
from tkinter import *

HISTORY_FILE = "history.txt"


# 1. 주소 나누기: https://pypi.org/search -> (https, pypi.org, 443, /search)
def parse_url(url):
    scheme, rest = url.split("://", 1)
    if "/" not in rest:
        rest = rest + "/"
    host, path = rest.split("/", 1)
    path = "/" + path

    if scheme == "https":
        port = 443
    else:
        port = 80

    # example.org:8080 처럼 포트가 적혀 있으면 그걸 사용
    if ":" in host:
        host, port = host.split(":", 1)
        port = int(port)

    return scheme, host, port, path


# 2. 페이지 받아오기: 서버에 연결해서 "이 페이지 주세요" 요청을 보내고 HTML을 받음
def request(url, redirect_count=0):
    # 내 컴퓨터에 있는 html 파일이면 그냥 파일을 읽는다
    if url.startswith("file://") or os.path.exists(url):
        path = url.replace("file://", "")
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    scheme, host, port, path = parse_url(url)

    # 서버에 연결
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(5)
    if scheme == "https":
        ctx = ssl.create_default_context()
        s = ctx.wrap_socket(s, server_hostname=host)
    s.connect((host, port))

    # "이 페이지 주세요" 요청 보내기
    req = "GET " + path + " HTTP/1.1\r\n"
    req += "Host: " + host + "\r\n"
    req += "Connection: close\r\n"        # 다 보내면 연결을 끊어 달라고 요청
    req += "User-Agent: MiniBrowser\r\n"
    req += "\r\n"
    s.send(req.encode("utf-8"))

    # 응답을 전부 받기
    data = b""
    while True:
        chunk = s.recv(4096)
        if not chunk:
            break
        data += chunk
    s.close()

    # 헤더와 본문 나누기
    head, body = data.split(b"\r\n\r\n", 1)
    head = head.decode("utf-8", errors="replace")
    lines = head.split("\r\n")
    status = lines[0]                 # 예: HTTP/1.0 200 OK
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            key, value = line.split(":", 1)
            headers[key.strip().lower()] = value.strip()

    # 301, 302 같은 '다른 곳으로 가세요' 응답이면 따라간다 (최대 3번)
    code = status.split(" ")[1]
    if code in ["301", "302", "303", "307", "308"] and redirect_count < 3:
        new_url = headers.get("location", "")
        if new_url.startswith("/"):
            new_url = scheme + "://" + host + new_url
        return request(new_url, redirect_count + 1)

    # 내용을 여러 조각(chunk)으로 나눠 보낸 경우 다시 이어 붙인다
    if headers.get("transfer-encoding", "") == "chunked":
        body = join_chunks(body)

    # 글자 인코딩 확인 (없으면 utf-8)
    charset = "utf-8"
    content_type = headers.get("content-type", "")
    if "charset=" in content_type:
        charset = content_type.split("charset=")[1].strip()
    return body.decode(charset, errors="replace")


# 조각(chunk)으로 나눠 온 본문을 하나로 이어 붙임 (2번에서 사용)
def join_chunks(body):
    result = b""
    while True:
        size_line, body = body.split(b"\r\n", 1)
        size = int(size_line.split(b";")[0], 16)
        if size == 0:
            break
        result += body[:size]
        body = body[size + 2:]
    return result


# 3. 태그 빼기: <p>안녕</p> -> 안녕 처럼 태그를 지우고 글자만 남김
def remove_tags(html):
    # <script>, <style> 안의 내용은 글이 아니라서 통째로 지운다
    html = re.sub(r"<(script|style).*?</\1>", "", html, flags=re.S | re.I)

    text = ""
    in_tag = False
    for c in html:
        if c == "<":
            in_tag = True
        elif c == ">":
            in_tag = False
        elif not in_tag:
            text += c

    # 특수문자 바꾸기
    text = text.replace("&lt;", "<").replace("&gt;", ">")
    text = text.replace("&nbsp;", " ").replace("&quot;", '"').replace("&amp;", "&")

    # 빈 줄이 너무 많으면 정리
    lines = [line.strip() for line in text.split("\n")]
    result = []
    for line in lines:
        if line == "" and (len(result) == 0 or result[-1] == ""):
            continue
        result.append(line)
    return "\n".join(result)


# 4. 링크 찾기: 정규식으로 <a href="주소">의 주소만 모음
def find_links(html, base_url):
    links = []
    # <a ... href="주소"> 에서 주소 부분만 찾는다 (<link href=...> 같은 건 제외)
    for href in re.findall(r'<a\s[^>]*?href="(.*?)"', html, flags=re.I):
        if href.startswith("#") or href.startswith("mailto:") or href.startswith("javascript:"):
            continue
        if href.startswith("http"):
            full = href
        elif href.startswith("/") and "://" in base_url:
            scheme, host, port, path = parse_url(base_url)
            full = scheme + "://" + host + href
        else:
            # about.html 같은 상대 주소는 지금 주소 폴더 기준으로 붙인다
            if "/" in base_url:
                full = base_url[:base_url.rfind("/") + 1] + href
            else:
                full = href
        if full not in links:
            links.append(full)
    return links


# 5. 방문 기록: 방문한 주소를 history.txt에 저장하고 불러옴
def load_history():
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip()]
    except FileNotFoundError:
        return []


def save_history(url):
    with open(HISTORY_FILE, "a", encoding="utf-8") as f:
        f.write(url + "\n")


# 6. 화면: tkinter로 주소창, 본문, 링크 목록, 방문 기록 창을 만듦
def korean_font(size):
    system = platform.system()
    if system == "Windows":
        return ("맑은 고딕", size)
    elif system == "Darwin":
        return ("Apple SD Gothic Neo", size)
    return ("Noto Sans CJK KR", size)


class Browser:
    def __init__(self, window):
        self.window = window
        window.title("나만의 간단한 웹 브라우저")
        window.geometry("1000x620")

        # 위쪽: 주소창 + 이동 버튼
        top = Frame(window)
        top.pack(fill=X, padx=8, pady=8)
        Label(top, text="주소", font=korean_font(11)).pack(side=LEFT)
        self.address = Entry(top, font=korean_font(11))
        self.address.pack(side=LEFT, fill=X, expand=True, padx=6)
        self.address.bind("<Return>", lambda e: self.go())
        Button(top, text="이동", font=korean_font(11), command=self.go).pack(side=LEFT)

        # 가운데: 본문 / 오른쪽: 링크 목록, 방문 기록
        main = Frame(window)
        main.pack(fill=BOTH, expand=True, padx=8, pady=(0, 8))

        right = Frame(main, width=300)
        right.pack(side=RIGHT, fill=Y, padx=(8, 0))
        right.pack_propagate(False)

        Label(right, text="링크 목록 (더블클릭)", font=korean_font(10)).pack(anchor=W)
        self.link_box = Listbox(right, font=korean_font(9))
        self.link_box.pack(fill=BOTH, expand=True)
        self.link_box.bind("<Double-Button-1>", self.click_link)

        Label(right, text="방문 기록 (더블클릭)", font=korean_font(10)).pack(anchor=W, pady=(8, 0))
        self.history_box = Listbox(right, font=korean_font(9), height=8)
        self.history_box.pack(fill=X)
        self.history_box.bind("<Double-Button-1>", self.click_history)

        scroll = Scrollbar(main)
        scroll.pack(side=RIGHT, fill=Y)
        self.text = Text(main, font=korean_font(12), wrap=WORD, yscrollcommand=scroll.set)
        self.text.pack(side=LEFT, fill=BOTH, expand=True)
        scroll.config(command=self.text.yview)

        for url in load_history():
            self.history_box.insert(0, url)   # 최근 기록이 위로

        self.show_text("주소를 입력하고 [이동]을 눌러 보세요.\n예) test.html  또는  https://example.org")

    def show_text(self, content):
        self.text.config(state=NORMAL)
        self.text.delete("1.0", END)
        self.text.insert("1.0", content)
        self.text.config(state=DISABLED)     # 사용자가 본문을 고치지 못하게

    def go(self, url=None):
        if url is None:
            url = self.address.get().strip()
        if url == "":
            return
        # example.org 처럼 앞부분을 안 쓰면 https를 붙여 준다
        if "://" not in url and not os.path.exists(url):
            url = "https://" + url

        self.address.delete(0, END)
        self.address.insert(0, url)
        self.window.config(cursor="watch")
        self.window.update()

        try:
            html = request(url)
            self.show_text(remove_tags(html))
            self.link_box.delete(0, END)
            for link in find_links(html, url):
                self.link_box.insert(END, link)
            save_history(url)
            self.history_box.insert(0, url)
        except Exception as e:
            self.show_text("페이지를 불러오지 못했어요.\n\n이유: " + str(e))
        finally:
            self.window.config(cursor="")

    def click_link(self, event):
        if self.link_box.curselection():
            self.go(self.link_box.get(self.link_box.curselection()[0]))

    def click_history(self, event):
        if self.history_box.curselection():
            self.go(self.history_box.get(self.history_box.curselection()[0]))


if __name__ == "__main__":
    window = Tk()
    Browser(window)
    window.mainloop()
