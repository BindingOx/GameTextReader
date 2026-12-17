"""System tray support (minimize to tray) for GameTextReader."""
import os
import queue
import sys
import threading

if sys.platform.startswith('win'):
    import win32con
    import win32gui

WM_TRAYICON = win32con.WM_USER + 20


def _resolve_icon_path():
    candidates = []
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        candidates.append(os.path.join(meipass, 'Assets', 'icon.ico'))
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(os.path.join(project_root, 'Assets', 'icon.ico'))
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


class TrayIcon:
    """Runs a hidden Win32 window that owns the notification-area icon."""

    def __init__(self, action_queue, tooltip, icon_path=None):
        self._queue = action_queue
        self._tooltip = tooltip
        self._icon_path = icon_path
        self._hwnd = None
        self._hicon = None
        self._thread = None
        self._ready = threading.Event()

    def start(self):
        self._thread = threading.Thread(target=self._run, name='GameTextReaderTray', daemon=True)
        self._thread.start()
        self._ready.wait(2.0)
        return self._ready.is_set()

    def stop(self):
        hwnd = self._hwnd
        if hwnd:
            try:
                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            except Exception:
                pass
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(1.0)

    def _run(self):
        try:
            hinst = win32gui.GetModuleHandle(None)
            wc = win32gui.WNDCLASS()
            wc.hInstance = hinst
            wc.lpszClassName = 'GameTextReaderTrayWindow'
            wc.lpfnWndProc = self._wndproc
            try:
                win32gui.RegisterClass(wc)
            except win32gui.error:
                pass

            self._hicon = None
            if self._icon_path and os.path.exists(self._icon_path):
                try:
                    self._hicon = win32gui.LoadImage(
                        hinst, self._icon_path, win32con.IMAGE_ICON, 0, 0,
                        win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE)
                except Exception:
                    self._hicon = None
            if not self._hicon:
                self._hicon = win32gui.LoadIcon(0, win32con.IDI_APPLICATION)

            self._hwnd = win32gui.CreateWindow(
                wc.lpszClassName, 'GameTextReaderTray', 0, 0, 0, 0, 0,
                0, 0, hinst, None)

            nid = (self._hwnd, 0,
                   win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP,
                   WM_TRAYICON, self._hicon, self._tooltip)
            win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, nid)
            self._ready.set()
            win32gui.PumpMessages()
        except Exception as e:
            print(f"[WARNING] System: Tray icon failed: {e}")
            self._ready.set()
        finally:
            self._hwnd = None

    def _show_menu(self):
        menu = None
        try:
            menu = win32gui.CreatePopupMenu()
            win32gui.AppendMenu(menu, win32con.MF_STRING, 1, 'Restore')
            win32gui.AppendMenu(menu, win32con.MF_STRING, 2, 'Exit')
            x, y = win32gui.GetCursorPos()
            win32gui.SetForegroundWindow(self._hwnd)
            cmd = win32gui.TrackPopupMenu(
                menu, win32con.TPM_RIGHTBUTTON | win32con.TPM_RETURNCMD,
                x, y, 0, self._hwnd, None)
            if cmd == 1:
                self._queue.put('restore')
            elif cmd == 2:
                self._queue.put('exit')
            win32gui.PostMessage(self._hwnd, win32con.WM_NULL, 0, 0)
        except Exception:
            pass
        finally:
            if menu:
                try:
                    win32gui.DestroyMenu(menu)
                except Exception:
                    pass

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAYICON:
            event = lparam & 0xFFFF
            if event in (win32con.WM_LBUTTONUP, win32con.WM_LBUTTONDBLCLK):
                self._queue.put('restore')
            elif event == win32con.WM_RBUTTONUP:
                self._show_menu()
            return 0
        if msg == win32con.WM_CLOSE:
            try:
                win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (hwnd, 0))
            except Exception:
                pass
            try:
                win32gui.DestroyWindow(hwnd)
            except Exception:
                pass
            win32gui.PostQuitMessage(0)
            return 0
        return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)


class TraySupportMixin:
    """Adds minimize-to-tray behavior to the main application class."""

    def _init_tray(self, root):
        self._tray_root = root
        self._tray_icon = None
        self._tray_poll_after_id = None
        self._minimize_check_after_id = None
        self._suppress_minimize_to_tray = False
        self._tray_action_queue = queue.Queue()
        try:
            root.bind('<Unmap>', self._on_root_unmap, add='+')
        except Exception:
            pass
        self._start_tray()

    def _start_tray(self):
        if not sys.platform.startswith('win'):
            return
        try:
            self._tray_icon = TrayIcon(
                self._tray_action_queue, 'GameTextReader', _resolve_icon_path())
            if self._tray_icon.start():
                self._poll_tray_actions()
        except Exception as e:
            print(f"[WARNING] System: Tray icon could not start: {e}")
            self._tray_icon = None

    def _stop_tray(self):
        try:
            root = getattr(self, '_tray_root', None)
            if root is not None:
                if self._tray_poll_after_id is not None:
                    try:
                        root.after_cancel(self._tray_poll_after_id)
                    except Exception:
                        pass
                if self._minimize_check_after_id is not None:
                    try:
                        root.after_cancel(self._minimize_check_after_id)
                    except Exception:
                        pass
            self._tray_poll_after_id = None
            self._minimize_check_after_id = None
            if getattr(self, '_tray_icon', None) is not None:
                self._tray_icon.stop()
                self._tray_icon = None
        except Exception:
            pass

    def _poll_tray_actions(self):
        try:
            icon = self._tray_icon
            if icon is None:
                return
            while True:
                try:
                    action = self._tray_action_queue.get_nowait()
                except queue.Empty:
                    break
                if action == 'restore':
                    self._restore_from_tray()
                elif action == 'exit':
                    self._restore_from_tray()
                    self.on_window_close()
                    return
            self._tray_poll_after_id = self._tray_root.after(150, self._poll_tray_actions)
        except Exception:
            self._tray_poll_after_id = None

    def _on_root_unmap(self, event):
        try:
            if event.widget is not self._tray_root:
                return
            if self._suppress_minimize_to_tray:
                return
            if self._minimize_check_after_id is None:
                self._minimize_check_after_id = self._tray_root.after(50, self._check_minimized)
        except Exception:
            pass

    def _check_minimized(self):
        self._minimize_check_after_id = None
        try:
            if self._tray_icon is None:
                return
            if self._tray_root.state() == 'iconic':
                self._suppress_minimize_to_tray = True
                try:
                    self._tray_root.withdraw()
                finally:
                    self._suppress_minimize_to_tray = False
        except Exception:
            pass

    def _restore_from_tray(self):
        try:
            self._tray_root.deiconify()
            self._tray_root.state('normal')
            self._tray_root.lift()
            self._tray_root.focus_force()
        except Exception:
            pass
