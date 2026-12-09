package com.example.bartender

import android.os.Handler
import android.os.Looper
import com.google.gson.Gson
import com.google.gson.JsonObject
import kotlinx.coroutines.*
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.util.concurrent.TimeUnit

class MIAFirebaseManager {

    companion object {
        private const val BASE_URL = "https://mia-bartender-default-rtdb.firebaseio.com"
        private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()
    }

    private val client = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(5, TimeUnit.SECONDS)
        .writeTimeout(5, TimeUnit.SECONDS)
        .build()

    private val gson = Gson()
    private val mainHandler = Handler(Looper.getMainLooper())
    private var listeningJob: Job? = null
    private var isListening = false

    var lastRequestedOrderId: String? = null
    private var notifiedOrderIds = mutableSetOf<String>()

    data class DispenserState(
        val isRobotOnline: Boolean,
        val isBusy: Boolean,
        val currentOrderId: String?,
        val currentOrderDrink: String?,
        val currentOrderStatus: String?,
        val telemetryAction: String?,
        val telemetryStep: Int,
        val telemetryTotalSteps: Int
    )

    fun startListening(
        scope: CoroutineScope,
        onStateUpdate: (DispenserState) -> Unit,
        onDrinkCompleted: (String) -> Unit
    ) {
        if (isListening) return
        isListening = true

        listeningJob = scope.launch(Dispatchers.IO) {
            var lastSuccessMs = 0L
            while (isActive && isListening) {
                try {
                    // Consulta unificada en 1 sola llamada para máximo ahorro de datos
                    val request = Request.Builder()
                        .url("$BASE_URL/dispenser.json")
                        .get()
                        .build()

                    val response = client.newCall(request).execute()
                    if (response.isSuccessful) {
                        val body = response.body?.string()
                        if (!body.isNullOrEmpty() && body != "null") {
                            lastSuccessMs = System.currentTimeMillis()
                            val json = gson.fromJson(body, JsonObject::class.java)

                            // 1. Heartbeat
                            val hbObj = json.getAsJsonObject("heartbeat")
                            val isRobotOnline = if (hbObj != null && hbObj.has("timestamp")) {
                                val ts = hbObj.get("timestamp").asLong
                                (System.currentTimeMillis() - ts) < 20000 // vivo si respondió hace < 20s
                            } else false
                            val piBusy = try {
                                hbObj?.get("is_busy")?.takeIf { !it.isJsonNull }?.asBoolean ?: false
                            } catch (_: Exception) { false }

                            // 2. Order
                            val orderObj = json.getAsJsonObject("order")
                            val orderId = orderObj?.get("id")?.asString
                            val drinkName = orderObj?.get("drink")?.asString
                            val orderStatus = orderObj?.get("status")?.asString

                            // 3. Telemetry
                            val telemObj = json.getAsJsonObject("telemetry")
                            val action = telemObj?.get("action")?.asString
                            val step = telemObj?.get("step")?.asInt ?: 0
                            val totalSteps = telemObj?.get("total_steps")?.asInt ?: 0
                            val isBusy = piBusy || (orderStatus == "pending" || orderStatus == "preparing")

                            // Notificación de bebida lista (solo para el pedido de este teléfono)
                            if (orderStatus == "completed" && orderId != null && orderId == lastRequestedOrderId && !notifiedOrderIds.contains(orderId)) {
                                notifiedOrderIds.add(orderId)
                                val finalDrink = drinkName ?: "tu cóctel"
                                mainHandler.post {
                                    onDrinkCompleted(finalDrink)
                                }
                            }

                            val state = DispenserState(
                                isRobotOnline = isRobotOnline,
                                isBusy = isBusy,
                                currentOrderId = orderId,
                                currentOrderDrink = drinkName,
                                currentOrderStatus = orderStatus,
                                telemetryAction = action,
                                telemetryStep = step,
                                telemetryTotalSteps = totalSteps
                            )

                            mainHandler.post {
                                onStateUpdate(state)
                            }
                        }
                    }
                } catch (e: Exception) {
                    // Si la red cae por >15s, caducar estado online para no mostrar "En Línea" falso
                    if (lastSuccessMs == 0L || (System.currentTimeMillis() - lastSuccessMs) > 15000L) {
                        val offlineState = DispenserState(
                            isRobotOnline = false,
                            isBusy = false,
                            currentOrderId = null,
                            currentOrderDrink = null,
                            currentOrderStatus = null,
                            telemetryAction = "Sin conexión con el servidor",
                            telemetryStep = 0,
                            telemetryTotalSteps = 0
                        )
                        mainHandler.post { onStateUpdate(offlineState) }
                    }
                }

                // Intervalo de actualización: 2.0s para optimizar recursos y batería
                delay(2000)
            }
        }
    }

    fun stopListening() {
        isListening = false
        listeningJob?.cancel()
        listeningJob = null
    }

    fun sendOrder(
        drinkName: String,
        scope: CoroutineScope,
        onSuccess: (String) -> Unit,
        onError: (String) -> Unit
    ) {
        val newOrderId = "mobile_${System.currentTimeMillis()}"
        lastRequestedOrderId = newOrderId

        val payload = mapOf(
            "id" to newOrderId,
            "drink" to drinkName,
            "status" to "pending",
            "requested_by" to "mobile_app",
            "timestamp" to System.currentTimeMillis()
        )
        val jsonString = gson.toJson(payload)

        scope.launch(Dispatchers.IO) {
            try {
                val request = Request.Builder()
                    .url("$BASE_URL/dispenser/order.json")
                    .patch(jsonString.toRequestBody(JSON_MEDIA_TYPE))
                    .build()

                val response = client.newCall(request).execute()
                if (response.isSuccessful) {
                    // Actualizar telemetría inicial
                    val telemPayload = mapOf(
                        "status" to "busy",
                        "action" to "Orden recibida desde app móvil: $drinkName...",
                        "step" to 0,
                        "total_steps" to 3,
                        "timestamp" to System.currentTimeMillis()
                    )
                    val telemReq = Request.Builder()
                        .url("$BASE_URL/dispenser/telemetry.json")
                        .patch(gson.toJson(telemPayload).toRequestBody(JSON_MEDIA_TYPE))
                        .build()
                    client.newCall(telemReq).execute()

                    mainHandler.post { onSuccess(newOrderId) }
                } else {
                    mainHandler.post { onError("Error en servidor: ${response.code}") }
                }
            } catch (e: Exception) {
                mainHandler.post { onError(e.message ?: "Fallo de conexión") }
            }
        }
    }

    data class CalibrationConfig(
        val tramo12: Float = 0.8f,
        val tramo23: Float = 0.8f,
        val tramo34: Float = 0.65f,
        val pump1: Float = 1.25f,
        val pump2: Float = 2.0f,
        val pump3: Float = 3.05f,
        val pump4: Float = 3.75f,
        val arranque: Float = 0.09f,
        val retroceso: Float = 0.88f,
        val pesoPor100Ml: Float = 0.0f,
        val mlPorSeg: Float = 40.0f,
        val cebado: Float = 0.1f,
        val overridePump1: Float = 0.0f,
        val overridePump2: Float = 0.0f,
        val overridePump3: Float = 0.0f,
        val overridePump4: Float = 0.0f,
        val revision: Int = 1
    )

    fun fetchCalibration(
        scope: CoroutineScope,
        onResult: (CalibrationConfig?) -> Unit
    ) {
        scope.launch(Dispatchers.IO) {
            var cfg: CalibrationConfig? = null
            try {
                val req = Request.Builder()
                    .url("$BASE_URL/dispenser/calibration.json")
                    .get()
                    .build()
                val resp = client.newCall(req).execute()
                if (resp.isSuccessful) {
                    val body = resp.body?.string()
                    if (!body.isNullOrEmpty() && body != "null") {
                        val json = gson.fromJson(body, JsonObject::class.java)
                        val tramos = json.getAsJsonObject("motor_tramos_seg")
                        val pumps = json.getAsJsonObject("bombas_tiempo_motor_seg")
                        val overrides = json.getAsJsonObject("bombas_segundos_override")
                        if (tramos != null && pumps != null) {
                            val defaults = CalibrationConfig()
                            fun JsonObject?.f(k: String, d: Float): Float =
                                try { this?.get(k)?.takeIf { !it.isJsonNull }?.asFloat ?: d } catch (_: Exception) { d }
                            val rev = try { json.get("revision")?.takeIf { !it.isJsonNull }?.asInt ?: 1 } catch (_: Exception) { 1 }

                            cfg = CalibrationConfig(
                                tramo12 = tramos.f("1_2", defaults.tramo12),
                                tramo23 = tramos.f("2_3", defaults.tramo23),
                                tramo34 = tramos.f("3_4", defaults.tramo34),
                                pump1 = pumps.f("pump_1", defaults.pump1),
                                pump2 = pumps.f("pump_2", defaults.pump2),
                                pump3 = pumps.f("pump_3", defaults.pump3),
                                pump4 = pumps.f("pump_4", defaults.pump4),
                                arranque = json.f("motor_arranque_seg", defaults.arranque),
                                retroceso = json.f("motor_factor_retroceso", defaults.retroceso),
                                pesoPor100Ml = json.f("motor_compensacion_peso_100ml", defaults.pesoPor100Ml),
                                mlPorSeg = json.f("bombas_ml_por_segundo", defaults.mlPorSeg),
                                cebado = json.f("bomba_segundos_cebado", defaults.cebado),
                                overridePump1 = overrides.f("pump_1", defaults.overridePump1),
                                overridePump2 = overrides.f("pump_2", defaults.overridePump2),
                                overridePump3 = overrides.f("pump_3", defaults.overridePump3),
                                overridePump4 = overrides.f("pump_4", defaults.overridePump4),
                                revision = rev
                            )
                        }
                    }
                }
            } catch (_: Exception) {}
            mainHandler.post { onResult(cfg) }
        }
    }

    fun saveCalibration(
        scope: CoroutineScope,
        cfg: CalibrationConfig,
        onComplete: (Boolean) -> Unit
    ) {
        val payload = mapOf(
            "motor_tramos_seg" to mapOf(
                "1_2" to cfg.tramo12,
                "2_3" to cfg.tramo23,
                "3_4" to cfg.tramo34
            ),
            "bombas_tiempo_motor_seg" to mapOf(
                "pump_1" to cfg.pump1,
                "pump_2" to cfg.pump2,
                "pump_3" to cfg.pump3,
                "pump_4" to cfg.pump4
            ),
            "bombas_segundos_override" to mapOf(
                "pump_1" to cfg.overridePump1,
                "pump_2" to cfg.overridePump2,
                "pump_3" to cfg.overridePump3,
                "pump_4" to cfg.overridePump4
            ),
            "motor_arranque_seg" to cfg.arranque,
            "motor_factor_retroceso" to cfg.retroceso,
            "motor_compensacion_peso_100ml" to cfg.pesoPor100Ml,
            "bombas_ml_por_segundo" to cfg.mlPorSeg,
            "bomba_segundos_cebado" to cfg.cebado,
            "revision" to cfg.revision,
            "source" to "android",
            "updated_at" to System.currentTimeMillis()
        )
        val jsonString = gson.toJson(payload)
        scope.launch(Dispatchers.IO) {
            try {
                val request = Request.Builder()
                    .url("$BASE_URL/dispenser/calibration.json")
                    .patch(jsonString.toRequestBody(JSON_MEDIA_TYPE))
                    .build()
                val response = client.newCall(request).execute()
                mainHandler.post { onComplete(response.isSuccessful) }
            } catch (_: Exception) {
                mainHandler.post { onComplete(false) }
            }
        }
    }

    fun sendEmergencyStop(
        scope: CoroutineScope,
        onComplete: (Boolean) -> Unit
    ) {
        val payload = mapOf(
            "stop" to true,
            "timestamp" to System.currentTimeMillis()
        )
        val jsonString = gson.toJson(payload)

        scope.launch(Dispatchers.IO) {
            try {
                val request = Request.Builder()
                    .url("$BASE_URL/dispenser/emergency.json")
                    .put(jsonString.toRequestBody(JSON_MEDIA_TYPE))
                    .build()

                val response = client.newCall(request).execute()
                mainHandler.post { onComplete(response.isSuccessful) }
            } catch (e: Exception) {
                mainHandler.post { onComplete(false) }
            }
        }
    }
}
