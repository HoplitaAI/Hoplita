
MEMORY = frozenset((
    "add_fact", "edit_fact", "delete_fact", "list_facts", "search_facts", "propose_memory_change",
    "add_lesson", "deactivate_lesson", "delete_lesson", "list_lessons", "search_lessons",
    "list_experience", "search_experience",
    "add_note", "delete_note", "list_categories",
    "recall", "session_brief", "session_moments", "session_read", "session_recall", "session_search",
    "chat_session_list", "chat_session_load", "chat_session_save", "chat_session_delete",
    "chat_session_prune", "chat_session_star", "sibling_search",
))

PROJECT = frozenset(("project_journal", "project_journal_search", "project_write",
                     "read_note", "update_note", "search_notes"))


def closed(names):
    return MEMORY.intersection(names)


class Muffled:

    def __init__(self, stream, hush):
        self._stream, self._hush = stream, hush

    def write(self, data):
        if self._hush():
            return len(data)
        return self._stream.write(data)

    def __getattr__(self, name):
        return getattr(self._stream, name)
