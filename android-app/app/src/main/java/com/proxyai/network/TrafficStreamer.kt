package com.proxyai.network

import android.util.Base64
import android.util.Log
import com.google.gson.Gson
import com.proxyai.vpn.HttpRequest
import com.proxyai.vpn.HttpResponse
import kotlinx.coroutines.*
import org.java_websocket.client.WebSocketClient
import org.java_websocket.handshake.ServerHandshake
import java.net.URI
import java.util.concurrent.ConcurrentLinkedQueue

class TrafficStreamer {

    companion object {
        private const val TAG = "TrafficStreamer"
        private const val RECONNECT_DELAY = 5000L
    }

    private var webSocket: WebSocketClient? = null
    private var serverUri: URI? = null
    private var connected = false
    private var shouldReconnect = true

    private val messageQueue = ConcurrentLinkedQueue<String>()
    private val gson = Gson()
    private val scope = CoroutineScope(Dispatchers.IO + SupervisorJob())

    suspend fun connect(host: String, port: Int) = withContext(Dispatchers.IO) {
        serverUri = URI("ws://$host:$port/traffic")
        shouldReconnect = true
        doConnect()
    }

    private fun doConnect() {
        val uri = serverUri ?: return

        webSocket = object : WebSocketClient(uri) {
            override fun onOpen(handshakedata: ServerHandshake?) {
                Log.i(TAG, "Connected to server")
                connected = true

                // Send queued messages
                while (messageQueue.isNotEmpty()) {
                    val msg = messageQueue.poll()
                    if (msg != null) {
                        send(msg)
                    }
                }
            }

            override fun onMessage(message: String?) {
                Log.d(TAG, "Server message: $message")
                // Handle server commands (replay, modify, etc.)
                handleServerMessage(message)
            }

            override fun onClose(code: Int, reason: String?, remote: Boolean) {
                Log.i(TAG, "Disconnected: $reason")
                connected = false

                if (shouldReconnect) {
                    scope.launch {
                        delay(RECONNECT_DELAY)
                        doConnect()
                    }
                }
            }

            override fun onError(ex: Exception?) {
                Log.e(TAG, "WebSocket error", ex)
            }
        }

        webSocket?.connect()
    }

    fun disconnect() {
        shouldReconnect = false
        webSocket?.close()
        webSocket = null
        connected = false
    }

    fun sendRequest(request: HttpRequest) {
        val message = TrafficMessage(
            type = "request",
            data = RequestData(
                id = request.id,
                timestamp = request.timestamp,
                method = request.method,
                url = request.url,
                host = request.host,
                path = request.path,
                headers = request.headers,
                body = request.body?.let { Base64.encodeToString(it, Base64.NO_WRAP) },
                isHttps = request.isHttps
            )
        )

        sendMessage(gson.toJson(message))
    }

    fun sendResponse(response: HttpResponse) {
        val message = TrafficMessage(
            type = "response",
            data = ResponseData(
                requestId = response.requestId,
                timestamp = response.timestamp,
                statusCode = response.statusCode,
                statusMessage = response.statusMessage,
                headers = response.headers,
                body = response.body?.let { Base64.encodeToString(it, Base64.NO_WRAP) }
            )
        )

        sendMessage(gson.toJson(message))
    }

    private fun sendMessage(json: String) {
        if (connected) {
            webSocket?.send(json)
        } else {
            messageQueue.offer(json)
        }
    }

    private fun handleServerMessage(message: String?) {
        if (message == null) return

        try {
            val command = gson.fromJson(message, ServerCommand::class.java)

            when (command.action) {
                "replay" -> {
                    // Replay a request
                    Log.d(TAG, "Replay command received for ${command.requestId}")
                }
                "modify" -> {
                    // Modify and replay
                    Log.d(TAG, "Modify command received")
                }
                "ping" -> {
                    sendMessage(gson.toJson(mapOf("type" to "pong")))
                }
            }

        } catch (e: Exception) {
            Log.e(TAG, "Error handling server message", e)
        }
    }
}

// Message types
data class TrafficMessage(
    val type: String,
    val data: Any
)

data class RequestData(
    val id: String,
    val timestamp: Long,
    val method: String,
    val url: String,
    val host: String,
    val path: String,
    val headers: Map<String, String>,
    val body: String?,
    val isHttps: Boolean
)

data class ResponseData(
    val requestId: String,
    val timestamp: Long,
    val statusCode: Int,
    val statusMessage: String,
    val headers: Map<String, String>,
    val body: String?
)

data class ServerCommand(
    val action: String,
    val requestId: String? = null,
    val data: Map<String, Any>? = null
)
