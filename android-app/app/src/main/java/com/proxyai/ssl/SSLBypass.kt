package com.proxyai.ssl

import android.content.Context
import android.util.Log
import java.security.SecureRandom
import java.security.cert.X509Certificate
import javax.net.ssl.*

object SSLBypass {

    private const val TAG = "SSLBypass"

    private var initialized = false

    fun initialize(context: Context) {
        if (initialized) return

        try {
            installTrustAllCerts()
            installHostnameVerifier()
            initialized = true
            Log.i(TAG, "SSL bypass initialized")
        } catch (e: Exception) {
            Log.e(TAG, "Failed to initialize SSL bypass", e)
        }
    }

    private fun installTrustAllCerts() {
        val trustAllCerts = arrayOf<TrustManager>(TrustAllX509TrustManager())

        val sslContext = SSLContext.getInstance("TLS")
        sslContext.init(null, trustAllCerts, SecureRandom())

        HttpsURLConnection.setDefaultSSLSocketFactory(sslContext.socketFactory)
    }

    private fun installHostnameVerifier() {
        HttpsURLConnection.setDefaultHostnameVerifier(TrustAllHostnameVerifier())
    }

    fun createTrustAllSocketFactory(): SSLSocketFactory {
        val trustAllCerts = arrayOf<TrustManager>(TrustAllX509TrustManager())
        val sslContext = SSLContext.getInstance("TLS")
        sslContext.init(null, trustAllCerts, SecureRandom())
        return sslContext.socketFactory
    }

    fun createTrustAllTrustManager(): X509TrustManager {
        return TrustAllX509TrustManager()
    }
}

class TrustAllX509TrustManager : X509TrustManager {
    override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {
        // Trust all
    }

    override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
        // Trust all
    }

    override fun getAcceptedIssuers(): Array<X509Certificate> {
        return arrayOf()
    }
}

class TrustAllHostnameVerifier : HostnameVerifier {
    override fun verify(hostname: String?, session: SSLSession?): Boolean {
        return true
    }
}
