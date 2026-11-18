package com.proxyai.ui

import android.os.Bundle
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import com.proxyai.R
import com.proxyai.storage.RequestStorage

class RequestDetailActivity : AppCompatActivity() {

    private lateinit var storage: RequestStorage

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_request_detail)

        storage = RequestStorage(this)

        val requestId = intent.getStringExtra("request_id") ?: return finish()

        val details = storage.getRequestDetails(requestId)
        if (details == null) {
            finish()
            return
        }

        // Request section
        findViewById<TextView>(R.id.tv_method_detail).text = details.request.method
        findViewById<TextView>(R.id.tv_url_detail).text = details.request.url

        val reqHeaders = StringBuilder()
        details.request.headers.forEach { (k, v) ->
            reqHeaders.append("$k: $v\n")
        }
        findViewById<TextView>(R.id.tv_request_headers).text = reqHeaders.toString()

        val reqBody = details.request.body?.let { String(it, Charsets.UTF_8) } ?: "(empty)"
        findViewById<TextView>(R.id.tv_request_body).text = reqBody

        // Response section
        if (details.response != null) {
            findViewById<TextView>(R.id.tv_status_detail).text =
                "${details.response.statusCode} ${details.response.statusMessage}"

            val resHeaders = StringBuilder()
            details.response.headers.forEach { (k, v) ->
                resHeaders.append("$k: $v\n")
            }
            findViewById<TextView>(R.id.tv_response_headers).text = resHeaders.toString()

            val resBody = details.response.body?.let { String(it, Charsets.UTF_8) } ?: "(empty)"
            findViewById<TextView>(R.id.tv_response_body).text = resBody
        } else {
            findViewById<TextView>(R.id.tv_status_detail).text = "No response"
            findViewById<TextView>(R.id.tv_response_headers).text = ""
            findViewById<TextView>(R.id.tv_response_body).text = ""
        }
    }
}
