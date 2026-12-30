
OPEN = frozenset((
    "intent", "load_tools", "alert", "call_council", "plan_and_orchestrate",
    "search_conversation", "search_working_memory",
    "search_web", "scrape_url", "screenshot_web", "call_api",
    "run_command", "exec_command", "background_run", "background_watch", "background_stop", "background_list",
    "terminal_open", "terminal_screen", "terminal_tabs", "terminal_type",
    "read_file", "read_folder", "list_dir", "see_image", "pdf_info", "office_info",
    "code_read_range", "code_read_smart", "code_search", "code_outline", "code_definition",
    "code_references", "code_deps", "code_diagnostics", "code_lint",
    "git_status", "git_diff", "git_log", "git_show",
    "hands_click", "hands_drag", "hands_key", "hands_screenshot", "hands_scroll", "hands_show",
    "hands_status", "hands_steps", "hands_tree", "hands_type", "hands_verify", "hands_watch",
    "hands_wheel", "hands_windows",
    "render_html", "dashboard_render", "canvas_see", "canvas_eval", "canvas_undo",
    "read_my_docs",
))


def closed(names):
    return frozenset(n for n in names if "." not in n and n not in OPEN)


class Muffled:

    def __init__(self, stream, hush):
        self._stream, self._hush = stream, hush

    def write(self, data):
        if self._hush():
            return len(data)
        return self._stream.write(data)

    def __getattr__(self, name):
        return getattr(self._stream, name)
