package com.proxyai.vpn

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Intent
import android.net.VpnService
import android.os.Build
import android.os.ParcelFileDescriptor
import android.util.Log
import com.proxyai.network.TrafficStreamer
import com.proxyai.ssl.SSLBypass
import com.proxyai.storage.RequestStorage
import com.proxyai.ui.MainActivity
import kotlinx.coroutines.*
import java.io.FileInputStream
import java.io.FileOutputStream
import java.net.InetSocketAddress
import java.nio.ByteBuffer
import java.nio.channels.DatagramChannel
import java.nio.channels.SocketChannel
import java.util.concurrent.ConcurrentHashMap

class ProxyVpnService : VpnService() {

    companion object {
        private const val TAG = "ProxyVpnService"
        private const val CHANNEL_ID = "proxyai_vpn"
        private const val NOTIFICATION_ID = 1

        var isRunning = false
            private set

        var instance: ProxyVpnService? = null
            private set
    }

    private var vpnInterface: ParcelFileDescriptor? = null
    private var running = false
    private val scope = CoroutineScope(Dispatchers.IO + SupervisorJob())

    private lateinit var trafficStreamer: TrafficStreamer
    private lateinit var requestStorage: RequestStorage
    private lateinit var packetHandler: PacketHandler

    // Connection tracking
    private val tcpConnections = ConcurrentHashMap<String, TcpConnection>()

    // Settings
    private var serverHost: String = ""
    private var serverPort: Int = 8765
    private var captureEnabled = true
    private var streamToServer = true

    override fun onCreate() {
        super.onCreate()
        instance = this

        trafficStreamer = TrafficStreamer()
        requestStorage = RequestStorage(applicationContext)
        packetHandler = PacketHandler(this)

        SSLBypass.initialize(applicationContext)

        createNotificationChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            "STOP" -> {
                stopVpn()
                return START_NOT_STICKY
            }
            "START" -> {
                serverHost = intent.getStringExtra("server_host") ?: ""
                serverPort = intent.getIntExtra("server_port", 8765)
                streamToServer = intent.getBooleanExtra("stream_to_server", true)

                startForeground(NOTIFICATION_ID, createNotification())
                startVpn()
            }
        }

        return START_STICKY
    }

    private fun startVpn() {
        if (running) return

        try {
            val builder = Builder()
                .setSession("ProxyAI")
                .addAddress("10.0.0.2", 32)
                .addRoute("0.0.0.0", 0)
                .addDnsServer("8.8.8.8")
                .addDnsServer("8.8.4.4")
                .setMtu(1500)
                .setBlocking(true)

            // Don't capture our own traffic
            builder.addDisallowedApplication(packageName)

            vpnInterface = builder.establish()

            if (vpnInterface == null) {
                Log.e(TAG, "Failed to establish VPN")
                stopSelf()
                return
            }

            running = true
            isRunning = true

            // Connect to server if enabled
            if (streamToServer && serverHost.isNotEmpty()) {
                scope.launch {
                    trafficStreamer.connect(serverHost, serverPort)
                }
            }

            // Start packet processing
            scope.launch {
                processPackets()
            }

            Log.i(TAG, "VPN started successfully")

        } catch (e: Exception) {
            Log.e(TAG, "Error starting VPN", e)
            stopSelf()
        }
    }

    private suspend fun processPackets() = withContext(Dispatchers.IO) {
        val vpnFd = vpnInterface?.fileDescriptor ?: return@withContext
        val input = FileInputStream(vpnFd)
        val output = FileOutputStream(vpnFd)

        val packet = ByteBuffer.allocate(32767)

        while (running) {
            try {
                packet.clear()
                val length = input.read(packet.array())

                if (length > 0) {
                    packet.limit(length)
                    packetHandler.handlePacket(packet, length, output)
                }

            } catch (e: Exception) {
                if (running) {
                    Log.e(TAG, "Error processing packet", e)
                }
            }
        }
    }

    fun onHttpRequest(request: HttpRequest) {
        // Store locally
        requestStorage.saveRequest(request)

        // Stream to server
        if (streamToServer) {
            scope.launch {
                trafficStreamer.sendRequest(request)
            }
        }

        Log.d(TAG, "HTTP: ${request.method} ${request.url}")
    }

    fun onHttpResponse(response: HttpResponse) {
        // Update stored request with response
        requestStorage.saveResponse(response)

        // Stream to server
        if (streamToServer) {
            scope.launch {
                trafficStreamer.sendResponse(response)
            }
        }

        Log.d(TAG, "Response: ${response.statusCode} for ${response.requestId}")
    }

    fun protect(socket: Int): Boolean {
        return super.protect(socket)
    }

    private fun stopVpn() {
        running = false
        isRunning = false

        scope.cancel()

        trafficStreamer.disconnect()

        vpnInterface?.close()
        vpnInterface = null

        tcpConnections.values.forEach { it.close() }
        tcpConnections.clear()

        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()

        Log.i(TAG, "VPN stopped")
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                "ProxyAI VPN",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "VPN capture service"
                setShowBadge(false)
            }

            val manager = getSystemService(NotificationManager::class.java)
            manager.createNotificationChannel(channel)
        }
    }

    private fun createNotification(): Notification {
        val stopIntent = Intent(this, ProxyVpnService::class.java).apply {
            action = "STOP"
        }
        val stopPendingIntent = PendingIntent.getService(
            this, 0, stopIntent,
            PendingIntent.FLAG_IMMUTABLE
        )

        val openIntent = Intent(this, MainActivity::class.java)
        val openPendingIntent = PendingIntent.getActivity(
            this, 0, openIntent,
            PendingIntent.FLAG_IMMUTABLE
        )

        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }.apply {
            setContentTitle("ProxyAI Active")
            setContentText("Capturing traffic...")
            setSmallIcon(android.R.drawable.ic_dialog_info)
            setContentIntent(openPendingIntent)
            addAction(android.R.drawable.ic_delete, "Stop", stopPendingIntent)
            setOngoing(true)
        }.build()
    }

    override fun onDestroy() {
        stopVpn()
        instance = null
        super.onDestroy()
    }

    override fun onRevoke() {
        stopVpn()
        super.onRevoke()
    }
}

// Data classes
data class HttpRequest(
    val id: String,
    val timestamp: Long,
    val method: String,
    val url: String,
    val host: String,
    val path: String,
    val headers: Map<String, String>,
    val body: ByteArray?,
    val isHttps: Boolean
)

data class HttpResponse(
    val requestId: String,
    val timestamp: Long,
    val statusCode: Int,
    val statusMessage: String,
    val headers: Map<String, String>,
    val body: ByteArray?
)

class TcpConnection(
    val srcIp: String,
    val srcPort: Int,
    val dstIp: String,
    val dstPort: Int
) {
    var socket: SocketChannel? = null
    var buffer = ByteBuffer.allocate(65536)

    fun close() {
        try {
            socket?.close()
        } catch (e: Exception) {}
    }
}
