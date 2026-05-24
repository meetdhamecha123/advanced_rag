"""OAuth2 Scope Definitions."""

class GoogleScopes:
    GMAIL_READ = ["https://www.googleapis.com/auth/gmail.readonly"]
    GMAIL_SEND = ["https://www.googleapis.com/auth/gmail.send"]
    GMAIL_MODIFY = ["https://www.googleapis.com/auth/gmail.modify"]
    GMAIL_FULL = GMAIL_READ + GMAIL_SEND + GMAIL_MODIFY
    DRIVE_READ = ["https://www.googleapis.com/auth/drive.readonly"]
    DRIVE_FULL = ["https://www.googleapis.com/auth/drive"]
    DOCS_READ = ["https://www.googleapis.com/auth/documents.readonly"]
    DOCS_FULL = ["https://www.googleapis.com/auth/documents"]
    SHEETS_READ = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
    SHEETS_FULL = ["https://www.googleapis.com/auth/spreadsheets"]
    USER_INFO = ["https://www.googleapis.com/auth/userinfo.email", "https://www.googleapis.com/auth/userinfo.profile", "openid"]

    @classmethod
    def phase_1_minimal(cls): return cls.USER_INFO + cls.GMAIL_READ
    @classmethod
    def phase_2_gmail_full(cls): return cls.USER_INFO + cls.GMAIL_FULL
    @classmethod
    def phase_4_workspace(cls): return cls.USER_INFO + cls.GMAIL_FULL + cls.DRIVE_FULL + cls.DOCS_FULL + cls.SHEETS_FULL

class SlackScopes:
    CHANNELS_READ = ["channels:read"]
    CHANNELS_HISTORY = ["channels:history"]
    CHAT_WRITE = ["chat:write"]
    FILES_READ = ["files:read"]
    FILES_WRITE = ["files:write"]
    USERS_READ = ["users:read"]

    @classmethod
    def phase_5_full(cls): return cls.CHANNELS_READ + cls.CHANNELS_HISTORY + cls.CHAT_WRITE + cls.FILES_READ + cls.FILES_WRITE + cls.USERS_READ
