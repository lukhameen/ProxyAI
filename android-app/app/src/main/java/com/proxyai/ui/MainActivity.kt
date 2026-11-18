package com.proxyai.ui

import android.app.Activity
import android.content.Intent
import android.net.VpnService
import android.os.Bundle
import android.view.View
import android.widget.*
import androidx.appcompat.app.AppCompatActivity
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.proxyai.R
import com.proxyai.storage.RequestStorage
import com.proxyai.storage.StoredRequest
import com.proxyai.vpn.ProxyVpnService
import java.text.SimpleDateFormat
import java.util.*

class MainActivity : AppCompatActivity() {

    companion object {
        private const val VPN_REQUEST_CODE = 100
    }

    private lateinit var storage: RequestStorage
    private lateinit var adapter: RequestAdapter

    private lateinit var btnStart: Button
    private lateinit var btnStop: Button
    private lateinit var etServerHost: EditText
    private lateinit var etServerPort: EditText
    private lateinit var cbStreamToServer: CheckBox
    private lateinit var tvStatus: TextView
    private lateinit var rvRequests: RecyclerView
    private lateinit var btnClear: Button
    private lateinit var btnExport: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        storage = RequestStorage(this)

        initViews()
        setupRecyclerView()
        updateUI()
    }

    private fun initViews() {
        btnStart = findViewById(R.id.btn_start)
        btnStop = findViewById(R.id.btn_stop)
        etServerHost = findViewById(R.id.et_server_host)
        etServerPort = findViewById(R.id.et_server_port)
        cbStreamToServer = findViewById(R.id.cb_stream_to_server)
        tvStatus = findViewById(R.id.tv_status)
        rvRequests = findViewById(R.id.rv_requests)
        btnClear = findViewById(R.id.btn_clear)
        btnExport = findViewById(R.id.btn_export)

        btnStart.setOnClickListener { startVpn() }
        btnStop.setOnClickListener { stopVpn() }
        btnClear.setOnClickListener { clearRequests() }
        btnExport.setOnClickListener { exportRequests() }

        // Load saved settings
        val prefs = getSharedPreferences("proxyai", MODE_PRIVATE)
        etServerHost.setText(prefs.getString("server_host", ""))
        etServerPort.setText(prefs.getInt("server_port", 8765).toString())
        cbStreamToServer.isChecked = prefs.getBoolean("stream_to_server", true)
    }

    private fun setupRecyclerView() {
        adapter = RequestAdapter { request ->
            // Open request details
            val intent = Intent(this, RequestDetailActivity::class.java)
            intent.putExtra("request_id", request.id)
            startActivity(intent)
        }

        rvRequests.layoutManager = LinearLayoutManager(this)
        rvRequests.adapter = adapter
    }

    private fun startVpn() {
        // Save settings
        val prefs = getSharedPreferences("proxyai", MODE_PRIVATE)
        prefs.edit().apply {
            putString("server_host", etServerHost.text.toString())
            putInt("server_port", etServerPort.text.toString().toIntOrNull() ?: 8765)
            putBoolean("stream_to_server", cbStreamToServer.isChecked)
            apply()
        }

        // Request VPN permission
        val intent = VpnService.prepare(this)
        if (intent != null) {
            startActivityForResult(intent, VPN_REQUEST_CODE)
        } else {
            onVpnPermissionGranted()
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)

        if (requestCode == VPN_REQUEST_CODE && resultCode == Activity.RESULT_OK) {
            onVpnPermissionGranted()
        }
    }

    private fun onVpnPermissionGranted() {
        val intent = Intent(this, ProxyVpnService::class.java).apply {
            action = "START"
            putExtra("server_host", etServerHost.text.toString())
            putExtra("server_port", etServerPort.text.toString().toIntOrNull() ?: 8765)
            putExtra("stream_to_server", cbStreamToServer.isChecked)
        }

        startForegroundService(intent)
        updateUI()

        Toast.makeText(this, "VPN started", Toast.LENGTH_SHORT).show()
    }

    private fun stopVpn() {
        val intent = Intent(this, ProxyVpnService::class.java).apply {
            action = "STOP"
        }
        startService(intent)
        updateUI()

        Toast.makeText(this, "VPN stopped", Toast.LENGTH_SHORT).show()
    }

    private fun updateUI() {
        val isRunning = ProxyVpnService.isRunning

        btnStart.isEnabled = !isRunning
        btnStop.isEnabled = isRunning
        etServerHost.isEnabled = !isRunning
        etServerPort.isEnabled = !isRunning
        cbStreamToServer.isEnabled = !isRunning

        tvStatus.text = if (isRunning) "Status: Capturing..." else "Status: Stopped"
        tvStatus.setTextColor(
            if (isRunning) 0xFF4CAF50.toInt() else 0xFFFF5722.toInt()
        )

        // Load requests
        refreshRequests()
    }

    private fun refreshRequests() {
        val requests = storage.getRequests()
        adapter.submitList(requests)
    }

    private fun clearRequests() {
        storage.clearAll()
        refreshRequests()
        Toast.makeText(this, "Requests cleared", Toast.LENGTH_SHORT).show()
    }

    private fun exportRequests() {
        val har = storage.exportToHar()

        // Save to file
        val filename = "proxyai_export_${System.currentTimeMillis()}.har"
        val file = java.io.File(getExternalFilesDir(null), filename)
        file.writeText(har)

        Toast.makeText(this, "Exported to ${file.absolutePath}", Toast.LENGTH_LONG).show()
    }

    override fun onResume() {
        super.onResume()
        updateUI()
    }
}

class RequestAdapter(
    private val onClick: (StoredRequest) -> Unit
) : RecyclerView.Adapter<RequestAdapter.ViewHolder>() {

    private var requests = listOf<StoredRequest>()

    fun submitList(list: List<StoredRequest>) {
        requests = list
        notifyDataSetChanged()
    }

    override fun onCreateViewHolder(parent: android.view.ViewGroup, viewType: Int): ViewHolder {
        val view = android.view.LayoutInflater.from(parent.context)
            .inflate(R.layout.item_request, parent, false)
        return ViewHolder(view)
    }

    override fun onBindViewHolder(holder: ViewHolder, position: Int) {
        holder.bind(requests[position])
    }

    override fun getItemCount() = requests.size

    inner class ViewHolder(view: View) : RecyclerView.ViewHolder(view) {
        private val tvMethod: TextView = view.findViewById(R.id.tv_method)
        private val tvUrl: TextView = view.findViewById(R.id.tv_url)
        private val tvStatus: TextView = view.findViewById(R.id.tv_status)
        private val tvTime: TextView = view.findViewById(R.id.tv_time)

        fun bind(request: StoredRequest) {
            tvMethod.text = request.method
            tvUrl.text = request.url
            tvStatus.text = request.statusCode?.toString() ?: "-"
            tvTime.text = SimpleDateFormat("HH:mm:ss", Locale.getDefault())
                .format(Date(request.timestamp))

            // Color code status
            tvStatus.setTextColor(when {
                request.statusCode == null -> 0xFF9E9E9E.toInt()
                request.statusCode < 300 -> 0xFF4CAF50.toInt()
                request.statusCode < 400 -> 0xFFFFC107.toInt()
                else -> 0xFFFF5722.toInt()
            })

            // Color code method
            tvMethod.setBackgroundColor(when (request.method) {
                "GET" -> 0xFF4CAF50.toInt()
                "POST" -> 0xFF2196F3.toInt()
                "PUT" -> 0xFFFFC107.toInt()
                "DELETE" -> 0xFFFF5722.toInt()
                else -> 0xFF9E9E9E.toInt()
            })

            itemView.setOnClickListener { onClick(request) }
        }
    }
}
