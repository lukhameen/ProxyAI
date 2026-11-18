package com.proxyai.storage

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import android.util.Base64
import com.google.gson.Gson
import com.proxyai.vpn.HttpRequest
import com.proxyai.vpn.HttpResponse

class RequestStorage(context: Context) : SQLiteOpenHelper(context, DB_NAME, null, DB_VERSION) {

    companion object {
        private const val DB_NAME = "proxyai.db"
        private const val DB_VERSION = 1

        private const val TABLE_REQUESTS = "requests"
        private const val TABLE_RESPONSES = "responses"
    }

    private val gson = Gson()

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("""
            CREATE TABLE $TABLE_REQUESTS (
                id TEXT PRIMARY KEY,
                timestamp INTEGER,
                method TEXT,
                url TEXT,
                host TEXT,
                path TEXT,
                headers TEXT,
                body BLOB,
                is_https INTEGER
            )
        """)

        db.execSQL("""
            CREATE TABLE $TABLE_RESPONSES (
                request_id TEXT PRIMARY KEY,
                timestamp INTEGER,
                status_code INTEGER,
                status_message TEXT,
                headers TEXT,
                body BLOB,
                FOREIGN KEY (request_id) REFERENCES $TABLE_REQUESTS(id)
            )
        """)

        db.execSQL("CREATE INDEX idx_requests_timestamp ON $TABLE_REQUESTS(timestamp)")
        db.execSQL("CREATE INDEX idx_requests_host ON $TABLE_REQUESTS(host)")
        db.execSQL("CREATE INDEX idx_requests_method ON $TABLE_REQUESTS(method)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        db.execSQL("DROP TABLE IF EXISTS $TABLE_RESPONSES")
        db.execSQL("DROP TABLE IF EXISTS $TABLE_REQUESTS")
        onCreate(db)
    }

    fun saveRequest(request: HttpRequest) {
        val db = writableDatabase

        val values = ContentValues().apply {
            put("id", request.id)
            put("timestamp", request.timestamp)
            put("method", request.method)
            put("url", request.url)
            put("host", request.host)
            put("path", request.path)
            put("headers", gson.toJson(request.headers))
            put("body", request.body)
            put("is_https", if (request.isHttps) 1 else 0)
        }

        db.insertWithOnConflict(TABLE_REQUESTS, null, values, SQLiteDatabase.CONFLICT_REPLACE)
    }

    fun saveResponse(response: HttpResponse) {
        val db = writableDatabase

        val values = ContentValues().apply {
            put("request_id", response.requestId)
            put("timestamp", response.timestamp)
            put("status_code", response.statusCode)
            put("status_message", response.statusMessage)
            put("headers", gson.toJson(response.headers))
            put("body", response.body)
        }

        db.insertWithOnConflict(TABLE_RESPONSES, null, values, SQLiteDatabase.CONFLICT_REPLACE)
    }

    fun getRequests(limit: Int = 100, offset: Int = 0): List<StoredRequest> {
        val db = readableDatabase
        val requests = mutableListOf<StoredRequest>()

        val cursor = db.rawQuery("""
            SELECT r.*, res.status_code, res.status_message
            FROM $TABLE_REQUESTS r
            LEFT JOIN $TABLE_RESPONSES res ON r.id = res.request_id
            ORDER BY r.timestamp DESC
            LIMIT ? OFFSET ?
        """, arrayOf(limit.toString(), offset.toString()))

        cursor.use {
            while (it.moveToNext()) {
                requests.add(StoredRequest(
                    id = it.getString(it.getColumnIndexOrThrow("id")),
                    timestamp = it.getLong(it.getColumnIndexOrThrow("timestamp")),
                    method = it.getString(it.getColumnIndexOrThrow("method")),
                    url = it.getString(it.getColumnIndexOrThrow("url")),
                    host = it.getString(it.getColumnIndexOrThrow("host")),
                    path = it.getString(it.getColumnIndexOrThrow("path")),
                    isHttps = it.getInt(it.getColumnIndexOrThrow("is_https")) == 1,
                    statusCode = it.getIntOrNull("status_code"),
                    statusMessage = it.getStringOrNull("status_message")
                ))
            }
        }

        return requests
    }

    fun getRequestDetails(requestId: String): RequestDetails? {
        val db = readableDatabase

        val cursor = db.rawQuery("""
            SELECT r.*, res.timestamp as res_timestamp, res.status_code, res.status_message,
                   res.headers as res_headers, res.body as res_body
            FROM $TABLE_REQUESTS r
            LEFT JOIN $TABLE_RESPONSES res ON r.id = res.request_id
            WHERE r.id = ?
        """, arrayOf(requestId))

        cursor.use {
            if (it.moveToFirst()) {
                @Suppress("UNCHECKED_CAST")
                return RequestDetails(
                    request = HttpRequest(
                        id = it.getString(it.getColumnIndexOrThrow("id")),
                        timestamp = it.getLong(it.getColumnIndexOrThrow("timestamp")),
                        method = it.getString(it.getColumnIndexOrThrow("method")),
                        url = it.getString(it.getColumnIndexOrThrow("url")),
                        host = it.getString(it.getColumnIndexOrThrow("host")),
                        path = it.getString(it.getColumnIndexOrThrow("path")),
                        headers = gson.fromJson(it.getString(it.getColumnIndexOrThrow("headers")), Map::class.java) as Map<String, String>,
                        body = it.getBlobOrNull("body"),
                        isHttps = it.getInt(it.getColumnIndexOrThrow("is_https")) == 1
                    ),
                    response = it.getIntOrNull("status_code")?.let { code ->
                        HttpResponse(
                            requestId = requestId,
                            timestamp = it.getLong(it.getColumnIndexOrThrow("res_timestamp")),
                            statusCode = code,
                            statusMessage = it.getString(it.getColumnIndexOrThrow("status_message")),
                            headers = gson.fromJson(it.getString(it.getColumnIndexOrThrow("res_headers")), Map::class.java) as Map<String, String>,
                            body = it.getBlobOrNull("res_body")
                        )
                    }
                )
            }
        }

        return null
    }

    fun searchRequests(query: String): List<StoredRequest> {
        val db = readableDatabase
        val requests = mutableListOf<StoredRequest>()

        val cursor = db.rawQuery("""
            SELECT r.*, res.status_code, res.status_message
            FROM $TABLE_REQUESTS r
            LEFT JOIN $TABLE_RESPONSES res ON r.id = res.request_id
            WHERE r.url LIKE ? OR r.host LIKE ? OR r.method LIKE ?
            ORDER BY r.timestamp DESC
            LIMIT 100
        """, arrayOf("%$query%", "%$query%", "%$query%"))

        cursor.use {
            while (it.moveToNext()) {
                requests.add(StoredRequest(
                    id = it.getString(it.getColumnIndexOrThrow("id")),
                    timestamp = it.getLong(it.getColumnIndexOrThrow("timestamp")),
                    method = it.getString(it.getColumnIndexOrThrow("method")),
                    url = it.getString(it.getColumnIndexOrThrow("url")),
                    host = it.getString(it.getColumnIndexOrThrow("host")),
                    path = it.getString(it.getColumnIndexOrThrow("path")),
                    isHttps = it.getInt(it.getColumnIndexOrThrow("is_https")) == 1,
                    statusCode = it.getIntOrNull("status_code"),
                    statusMessage = it.getStringOrNull("status_message")
                ))
            }
        }

        return requests
    }

    fun clearAll() {
        val db = writableDatabase
        db.execSQL("DELETE FROM $TABLE_RESPONSES")
        db.execSQL("DELETE FROM $TABLE_REQUESTS")
    }

    fun exportToHar(): String {
        val requests = getRequests(limit = 10000)
        val entries = requests.mapNotNull { req ->
            val details = getRequestDetails(req.id)
            details?.let {
                mapOf(
                    "startedDateTime" to java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'").format(java.util.Date(it.request.timestamp)),
                    "request" to mapOf(
                        "method" to it.request.method,
                        "url" to it.request.url,
                        "headers" to it.request.headers.map { (k, v) -> mapOf("name" to k, "value" to v) },
                        "postData" to it.request.body?.let { body ->
                            mapOf("text" to String(body, Charsets.UTF_8))
                        }
                    ),
                    "response" to it.response?.let { res ->
                        mapOf(
                            "status" to res.statusCode,
                            "statusText" to res.statusMessage,
                            "headers" to res.headers.map { (k, v) -> mapOf("name" to k, "value" to v) },
                            "content" to res.body?.let { body ->
                                mapOf("text" to Base64.encodeToString(body, Base64.NO_WRAP))
                            }
                        )
                    }
                )
            }
        }

        val har = mapOf(
            "log" to mapOf(
                "version" to "1.2",
                "creator" to mapOf("name" to "ProxyAI", "version" to "1.0"),
                "entries" to entries
            )
        )

        return gson.toJson(har)
    }

    // Extension functions
    private fun android.database.Cursor.getIntOrNull(column: String): Int? {
        val idx = getColumnIndex(column)
        return if (idx >= 0 && !isNull(idx)) getInt(idx) else null
    }

    private fun android.database.Cursor.getStringOrNull(column: String): String? {
        val idx = getColumnIndex(column)
        return if (idx >= 0 && !isNull(idx)) getString(idx) else null
    }

    private fun android.database.Cursor.getBlobOrNull(column: String): ByteArray? {
        val idx = getColumnIndex(column)
        return if (idx >= 0 && !isNull(idx)) getBlob(idx) else null
    }
}

data class StoredRequest(
    val id: String,
    val timestamp: Long,
    val method: String,
    val url: String,
    val host: String,
    val path: String,
    val isHttps: Boolean,
    val statusCode: Int?,
    val statusMessage: String?
)

data class RequestDetails(
    val request: HttpRequest,
    val response: HttpResponse?
)
