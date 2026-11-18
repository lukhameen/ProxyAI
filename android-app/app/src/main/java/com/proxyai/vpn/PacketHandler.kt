package com.proxyai.vpn

import android.util.Log
import java.io.FileOutputStream
import java.net.InetSocketAddress
import java.nio.ByteBuffer
import java.nio.channels.SocketChannel
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocketFactory

class PacketHandler(private val vpnService: ProxyVpnService) {

    companion object {
        private const val TAG = "PacketHandler"
        private const val IP_HEADER_MIN = 20
        private const val TCP_HEADER_MIN = 20
    }

    private val connections = ConcurrentHashMap<String, ConnectionState>()
    private val httpParser = HttpParser()

    fun handlePacket(packet: ByteBuffer, length: Int, output: FileOutputStream) {
        try {
            if (length < IP_HEADER_MIN) return

            val version = (packet.get(0).toInt() shr 4) and 0xF
            if (version != 4) return // Only IPv4 for now

            val protocol = packet.get(9).toInt() and 0xFF

            when (protocol) {
                6 -> handleTcp(packet, length, output)   // TCP
                17 -> handleUdp(packet, length, output)  // UDP
                else -> forwardPacket(packet, length, output)
            }

        } catch (e: Exception) {
            Log.e(TAG, "Error handling packet", e)
        }
    }

    private fun handleTcp(packet: ByteBuffer, length: Int, output: FileOutputStream) {
        val ipHeaderLen = (packet.get(0).toInt() and 0x0F) * 4
        if (length < ipHeaderLen + TCP_HEADER_MIN) return

        // Extract IP addresses
        val srcIp = formatIp(packet.getInt(12))
        val dstIp = formatIp(packet.getInt(16))

        // Extract ports
        val srcPort = ((packet.get(ipHeaderLen).toInt() and 0xFF) shl 8) or
                      (packet.get(ipHeaderLen + 1).toInt() and 0xFF)
        val dstPort = ((packet.get(ipHeaderLen + 2).toInt() and 0xFF) shl 8) or
                      (packet.get(ipHeaderLen + 3).toInt() and 0xFF)

        // TCP flags
        val tcpHeaderLen = ((packet.get(ipHeaderLen + 12).toInt() shr 4) and 0xF) * 4
        val flags = packet.get(ipHeaderLen + 13).toInt() and 0xFF

        val isSyn = (flags and 0x02) != 0
        val isAck = (flags and 0x10) != 0
        val isFin = (flags and 0x01) != 0
        val isRst = (flags and 0x04) != 0

        val connectionKey = "$srcIp:$srcPort-$dstIp:$dstPort"

        // Handle connection state
        if (isSyn && !isAck) {
            // New connection
            initiateConnection(connectionKey, srcIp, srcPort, dstIp, dstPort)
        }

        // Extract payload
        val payloadOffset = ipHeaderLen + tcpHeaderLen
        if (length > payloadOffset) {
            val payloadLen = length - payloadOffset
            val payload = ByteArray(payloadLen)
            packet.position(payloadOffset)
            packet.get(payload)

            processPayload(connectionKey, dstIp, dstPort, payload)
        }

        // Forward the packet
        forwardPacket(packet, length, output)

        if (isFin || isRst) {
            connections.remove(connectionKey)
        }
    }

    private fun initiateConnection(key: String, srcIp: String, srcPort: Int, dstIp: String, dstPort: Int) {
        val state = ConnectionState(
            srcIp = srcIp,
            srcPort = srcPort,
            dstIp = dstIp,
            dstPort = dstPort,
            isHttps = dstPort == 443
        )
        connections[key] = state

        Log.d(TAG, "New connection: $key (HTTPS: ${state.isHttps})")
    }

    private fun processPayload(connectionKey: String, dstIp: String, dstPort: Int, payload: ByteArray) {
        val state = connections[connectionKey] ?: return

        // Add to buffer
        state.buffer.addAll(payload.toList())

        // Try to parse HTTP
        if (state.isHttps) {
            // For HTTPS, we intercept via MITM proxy approach
            handleHttpsPayload(state, payload)
        } else {
            // Plain HTTP - parse directly
            handleHttpPayload(state)
        }
    }

    private fun handleHttpPayload(state: ConnectionState) {
        val data = state.buffer.toByteArray()
        val dataStr = String(data, Charsets.UTF_8)

        // Check if it's an HTTP request
        if (httpParser.isHttpRequest(dataStr)) {
            val request = httpParser.parseRequest(dataStr, state.dstIp, state.dstPort, false)
            if (request != null) {
                vpnService.onHttpRequest(request)
                state.buffer.clear()
                state.currentRequestId = request.id
            }
        }
        // Check if it's an HTTP response
        else if (httpParser.isHttpResponse(dataStr) && state.currentRequestId != null) {
            val response = httpParser.parseResponse(dataStr, state.currentRequestId!!)
            if (response != null) {
                vpnService.onHttpResponse(response)
                state.buffer.clear()
                state.currentRequestId = null
            }
        }
    }

    private fun handleHttpsPayload(state: ConnectionState, payload: ByteArray) {
        // For HTTPS, we need to do MITM
        // This requires the SSL bypass module to work
        // The actual decryption happens in the SSL bypass layer

        // Check for TLS Client Hello
        if (payload.size > 5 && payload[0] == 0x16.toByte()) {
            Log.d(TAG, "TLS handshake detected to ${state.dstIp}:${state.dstPort}")
        }
    }

    private fun handleUdp(packet: ByteBuffer, length: Int, output: FileOutputStream) {
        // Forward UDP packets directly for now
        // Could add DNS interception here
        forwardPacket(packet, length, output)
    }

    private fun forwardPacket(packet: ByteBuffer, length: Int, output: FileOutputStream) {
        try {
            packet.position(0)
            output.write(packet.array(), 0, length)
        } catch (e: Exception) {
            Log.e(TAG, "Error forwarding packet", e)
        }
    }

    private fun formatIp(ip: Int): String {
        return "${(ip shr 24) and 0xFF}.${(ip shr 16) and 0xFF}.${(ip shr 8) and 0xFF}.${ip and 0xFF}"
    }
}

class ConnectionState(
    val srcIp: String,
    val srcPort: Int,
    val dstIp: String,
    val dstPort: Int,
    val isHttps: Boolean
) {
    val buffer = mutableListOf<Byte>()
    var currentRequestId: String? = null
}

class HttpParser {

    private val requestMethods = listOf("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "CONNECT")

    fun isHttpRequest(data: String): Boolean {
        val firstLine = data.lineSequence().firstOrNull() ?: return false
        return requestMethods.any { firstLine.startsWith(it) }
    }

    fun isHttpResponse(data: String): Boolean {
        return data.startsWith("HTTP/")
    }

    fun parseRequest(data: String, host: String, port: Int, isHttps: Boolean): HttpRequest? {
        try {
            val lines = data.lines()
            if (lines.isEmpty()) return null

            val requestLine = lines[0].split(" ")
            if (requestLine.size < 3) return null

            val method = requestLine[0]
            val path = requestLine[1]

            val headers = mutableMapOf<String, String>()
            var bodyStartIndex = -1

            for (i in 1 until lines.size) {
                val line = lines[i]
                if (line.isEmpty()) {
                    bodyStartIndex = i + 1
                    break
                }
                val colonIndex = line.indexOf(':')
                if (colonIndex > 0) {
                    val key = line.substring(0, colonIndex).trim()
                    val value = line.substring(colonIndex + 1).trim()
                    headers[key] = value
                }
            }

            val actualHost = headers["Host"] ?: host
            val body = if (bodyStartIndex > 0 && bodyStartIndex < lines.size) {
                lines.subList(bodyStartIndex, lines.size).joinToString("\n").toByteArray()
            } else null

            val scheme = if (isHttps) "https" else "http"
            val url = "$scheme://$actualHost$path"

            return HttpRequest(
                id = UUID.randomUUID().toString(),
                timestamp = System.currentTimeMillis(),
                method = method,
                url = url,
                host = actualHost,
                path = path,
                headers = headers,
                body = body,
                isHttps = isHttps
            )

        } catch (e: Exception) {
            return null
        }
    }

    fun parseResponse(data: String, requestId: String): HttpResponse? {
        try {
            val lines = data.lines()
            if (lines.isEmpty()) return null

            val statusLine = lines[0].split(" ", limit = 3)
            if (statusLine.size < 2) return null

            val statusCode = statusLine[1].toIntOrNull() ?: return null
            val statusMessage = if (statusLine.size > 2) statusLine[2] else ""

            val headers = mutableMapOf<String, String>()
            var bodyStartIndex = -1

            for (i in 1 until lines.size) {
                val line = lines[i]
                if (line.isEmpty()) {
                    bodyStartIndex = i + 1
                    break
                }
                val colonIndex = line.indexOf(':')
                if (colonIndex > 0) {
                    val key = line.substring(0, colonIndex).trim()
                    val value = line.substring(colonIndex + 1).trim()
                    headers[key] = value
                }
            }

            val body = if (bodyStartIndex > 0 && bodyStartIndex < lines.size) {
                lines.subList(bodyStartIndex, lines.size).joinToString("\n").toByteArray()
            } else null

            return HttpResponse(
                requestId = requestId,
                timestamp = System.currentTimeMillis(),
                statusCode = statusCode,
                statusMessage = statusMessage,
                headers = headers,
                body = body
            )

        } catch (e: Exception) {
            return null
        }
    }
}
