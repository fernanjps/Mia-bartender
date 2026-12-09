package com.example.bartender

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.text.InputType
import java.util.Locale
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.EditText
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.lifecycleScope
import com.google.android.material.bottomsheet.BottomSheetDialog
import com.google.android.material.button.MaterialButton
import com.google.android.material.card.MaterialCardView
import com.google.android.material.snackbar.Snackbar

class MainActivity : AppCompatActivity() {

    private val firebaseManager = MIAFirebaseManager()

    private lateinit var viewStatusDot: View
    private lateinit var tvRobotStatus: TextView
    private lateinit var cardOrderStatus: MaterialCardView
    private lateinit var tvOrderStepBadge: TextView
    private lateinit var tvCurrentDrinkTitle: TextView
    private lateinit var tvCurrentActionDetail: TextView
    private lateinit var progressOrder: ProgressBar
    private lateinit var containerCocktails: LinearLayout
    private lateinit var btnEmergencyStop: MaterialButton

    // Vistas del Asistente de Voz Continuo de MIA
    private lateinit var cardVoiceAssistant: MaterialCardView
    private lateinit var ivVoiceMicIcon: ImageView
    private lateinit var tvVoiceTitle: TextView
    private lateinit var tvVoiceHint: TextView
    private lateinit var btnToggleVoice: MaterialButton

    // Motor de Reconocimiento de Voz (Push-to-Talk: sin pitidos en bucle)
    private var speechRecognizer: SpeechRecognizer? = null
    private var speechIntent: Intent? = null
    private var isListening = false

    // Motor de Voz / Síntesis TTS de MIA (Respuestas habladas como en la Web)
    private var textToSpeech: TextToSpeech? = null
    private var isTtsReady = false
    private var isMiaSpeaking = false
    private var lastVoiceOrderTimestamp = 0L

    private var isRobotOnline = false
    private var currentMachineBusy = false
    private var lastRobotState: MIAFirebaseManager.DispenserState? = null
    private var showNonAlcoholicOnly = false
    private lateinit var btnTabAlcoholic: MaterialButton
    private lateinit var btnTabNonAlcoholic: MaterialButton
    private val orderButtons = mutableListOf<MaterialButton>()

    private val requestNotificationPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { isGranted: Boolean ->
        if (isGranted) {
            Toast.makeText(this, "Notificaciones del bar activadas", Toast.LENGTH_SHORT).show()
        }
    }

    private val requestAudioPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { isGranted: Boolean ->
        if (isGranted) {
            startListeningOnce()
        } else {
            resetVoiceIdleUi()
            Toast.makeText(this, "Permiso de micrófono necesario para ordenar por voz", Toast.LENGTH_LONG).show()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        val rootLayout = findViewById<View>(R.id.root_layout)
        val scrollMain = findViewById<View>(R.id.scroll_main)
        val cardEmergencyStop = findViewById<View>(R.id.card_emergency_stop)
        val baseScrollTop = scrollMain.paddingTop
        val baseScrollBottom = scrollMain.paddingBottom
        val baseEmergencyMarginBottom =
            (cardEmergencyStop.layoutParams as? ViewGroup.MarginLayoutParams)?.bottomMargin ?: 0

        ViewCompat.setOnApplyWindowInsetsListener(rootLayout) { _, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            scrollMain.setPadding(
                scrollMain.paddingLeft,
                baseScrollTop + bars.top,
                scrollMain.paddingRight,
                baseScrollBottom + bars.bottom
            )
            (cardEmergencyStop.layoutParams as? ViewGroup.MarginLayoutParams)?.let { lp ->
                if (lp.bottomMargin != baseEmergencyMarginBottom + bars.bottom) {
                    lp.bottomMargin = baseEmergencyMarginBottom + bars.bottom
                    cardEmergencyStop.layoutParams = lp
                }
            }
            insets
        }
        ViewCompat.requestApplyInsets(rootLayout)

        NotificationHelper.createNotificationChannel(this)
        checkNotificationPermission()

        initViews()
        populateCocktailsMenu()

        initVoiceEngine()
        initTtsEngine()
        resetVoiceIdleUi()
    }

    private fun checkNotificationPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(
                    this,
                    Manifest.permission.POST_NOTIFICATIONS
                ) != PackageManager.PERMISSION_GRANTED
            ) {
                requestNotificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
    }

    private fun checkAudioPermission() {
        if (ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.RECORD_AUDIO
            ) != PackageManager.PERMISSION_GRANTED
        ) {
            requestAudioPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
        } else {
            startListeningOnce()
        }
    }

    private fun initViews() {
        viewStatusDot = findViewById(R.id.view_status_dot)
        tvRobotStatus = findViewById(R.id.tv_robot_status)
        cardOrderStatus = findViewById(R.id.card_order_status)
        tvOrderStepBadge = findViewById(R.id.tv_order_step_badge)
        tvCurrentDrinkTitle = findViewById(R.id.tv_current_drink_title)
        tvCurrentActionDetail = findViewById(R.id.tv_current_action_detail)
        progressOrder = findViewById(R.id.progress_order)
        containerCocktails = findViewById(R.id.container_cocktails)
        btnEmergencyStop = findViewById(R.id.btn_emergency_stop)

        // Asistente de Voz Continuo
        cardVoiceAssistant = findViewById(R.id.card_voice_assistant)
        ivVoiceMicIcon = findViewById(R.id.iv_voice_mic_icon)
        tvVoiceTitle = findViewById(R.id.tv_voice_title)
        tvVoiceHint = findViewById(R.id.tv_voice_hint)
        btnToggleVoice = findViewById(R.id.btn_toggle_voice)

        btnToggleVoice.setOnClickListener { togglePushToTalk() }
        cardVoiceAssistant.setOnClickListener { togglePushToTalk() }

        btnEmergencyStop.setOnClickListener {
            showEmergencyStopSheet()
        }

        findViewById<ImageButton>(R.id.btn_admin_calibration).setOnClickListener {
            promptAdminPinForCalibration()
        }

        btnTabAlcoholic = findViewById(R.id.btn_tab_alcoholic)
        btnTabNonAlcoholic = findViewById(R.id.btn_tab_non_alcoholic)
        btnTabAlcoholic.setOnClickListener {
            if (showNonAlcoholicOnly) {
                showNonAlcoholicOnly = false
                updateCategoryTabStyles()
                populateCocktailsMenu()
            }
        }
        btnTabNonAlcoholic.setOnClickListener {
            if (!showNonAlcoholicOnly) {
                showNonAlcoholicOnly = true
                updateCategoryTabStyles()
                populateCocktailsMenu()
            }
        }
        updateCategoryTabStyles()
    }

    private fun togglePushToTalk() {
        if (isMiaSpeaking) {
            try { textToSpeech?.stop() } catch (_: Exception) {}
            isMiaSpeaking = false
        }
        if (isListening) {
            stopListeningInternal()
            return
        }
        checkAudioPermission()
    }

    // ==========================================
    // MOTOR DE RECONOCIMIENTO DE VOZ PUSH-TO-TALK
    // ==========================================
    private fun initVoiceEngine() {
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            tvVoiceTitle.text = "VOZ NO DISPONIBLE"
            tvVoiceHint.text = "Este dispositivo no cuenta con servicio de reconocimiento de voz"
            return
        }

        speechIntent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "es-MX")
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, "es-MX")
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
        }

        speechRecognizer = SpeechRecognizer.createSpeechRecognizer(this)
        speechRecognizer?.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(params: Bundle?) {
                isListening = true
                tvVoiceTitle.text = "ESCUCHANDO..."
                tvVoiceTitle.setTextColor(ContextCompat.getColor(this@MainActivity, R.color.neon_amber))
                tvVoiceHint.text = "Habla ahora para pedir tu cóctel..."
                cardVoiceAssistant.strokeColor = ContextCompat.getColor(this@MainActivity, R.color.neon_amber)
                ivVoiceMicIcon.setColorFilter(ContextCompat.getColor(this@MainActivity, R.color.neon_amber))
            }

            override fun onBeginningOfSpeech() {
                tvVoiceHint.text = "Te escucho..."
            }

            override fun onRmsChanged(rmsdB: Float) {}

            override fun onBufferReceived(buffer: ByteArray?) {}

            override fun onEndOfSpeech() {
                isListening = false
            }

            override fun onError(error: Int) {
                isListening = false
                if (!isMiaSpeaking) {
                    resetVoiceIdleUi()
                }
            }

            override fun onResults(results: Bundle?) {
                isListening = false
                if (isMiaSpeaking) {
                    return
                }
                val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                if (!matches.isNullOrEmpty()) {
                    processSpokenText(matches)
                } else {
                    resetVoiceIdleUi()
                }
            }

            override fun onPartialResults(partialResults: Bundle?) {
                if (isMiaSpeaking) return
                val matches = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                if (!matches.isNullOrEmpty()) {
                    tvVoiceHint.text = "«${matches[0]}»"
                }
            }

            override fun onEvent(eventType: Int, params: Bundle?) {}
        })
    }

    private fun startListeningOnce() {
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            tvVoiceTitle.text = "VOZ NO DISPONIBLE"
            tvVoiceHint.text = "Este dispositivo no cuenta con servicio de reconocimiento de voz"
            return
        }
        if (speechRecognizer == null) {
            initVoiceEngine()
        }
        if (isListening || isFinishing || isDestroyed || isMiaSpeaking) return
        try {
            speechRecognizer?.startListening(speechIntent)
        } catch (e: Exception) {
            resetVoiceIdleUi()
        }
    }

    private fun stopListeningInternal() {
        try {
            speechRecognizer?.cancel()
            speechRecognizer?.stopListening()
        } catch (e: Exception) {}
        isListening = false
        resetVoiceIdleUi()
    }

    private fun resetVoiceIdleUi() {
        if (isMiaSpeaking) return
        tvVoiceTitle.text = "TOCA PARA HABLAR CON MIA"
        tvVoiceTitle.setTextColor(ContextCompat.getColor(this, R.color.neon_cyan))
        tvVoiceHint.text = "Pulsa el micrófono y pide tu cóctel sin pitidos"
        cardVoiceAssistant.strokeColor = ContextCompat.getColor(this, R.color.card_stroke)
        ivVoiceMicIcon.setColorFilter(ContextCompat.getColor(this, R.color.neon_cyan))
    }

    // ==========================================
    // MOTOR DE SÍNTESIS DE VOZ (TTS) DE MIA
    // ==========================================
    private fun initTtsEngine() {
        textToSpeech = TextToSpeech(this) { status ->
            if (status == TextToSpeech.SUCCESS) {
                val locale = Locale("es", "MX")
                val result = textToSpeech?.setLanguage(locale)
                if (result == TextToSpeech.LANG_MISSING_DATA || result == TextToSpeech.LANG_NOT_SUPPORTED) {
                    textToSpeech?.setLanguage(Locale("es", "ES"))
                }
                textToSpeech?.setPitch(1.08f)
                textToSpeech?.setSpeechRate(1.03f)
                isTtsReady = true

                textToSpeech?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) {
                        isMiaSpeaking = true
                        runOnUiThread {
                            stopListeningInternal()
                        }
                    }

                    override fun onDone(utteranceId: String?) {
                        isMiaSpeaking = false
                    }

                    override fun onError(utteranceId: String?) {
                        isMiaSpeaking = false
                    }
                })
            }
        }
    }

    private fun speakMIA(message: String) {
        if (!isTtsReady || textToSpeech == null) return
        
        // Bloqueo inmediato anti-eco antes de hablar
        isMiaSpeaking = true
        stopListeningInternal()

        val utteranceId = "MIA_UTTERANCE_${System.currentTimeMillis()}"
        textToSpeech?.speak(message, TextToSpeech.QUEUE_FLUSH, null, utteranceId)
    }

    // ==========================================
    // PROCESAMIENTO INTELIGENTE DE COMANDOS DE VOZ Y DIÁLOGO
    // ==========================================
    private fun processSpokenText(matches: List<String>) {
        if (isMiaSpeaking) return

        val fullText = matches[0].lowercase().trim()
        val normalized = fullText
            .replace("á", "a")
            .replace("é", "e")
            .replace("í", "i")
            .replace("ó", "o")
            .replace("ú", "u")

        // 1. Comprobar activación por Wake-Word ("mía", "mia")
        val hasWakeWord = normalized.contains("mia")

        // 2. Pedidos de cócteles por voz (en modo Push-to-Talk basta nombrar el cóctel)
        var detectedDrink: String? = null
        when {
            normalized.contains("destornillador") || normalized.contains("screwdriver") -> detectedDrink = "Destornillador"
            normalized.contains("vodka toronja fizz") || normalized.contains("toronja fizz") -> detectedDrink = "Vodka Toronja Fizz"
            normalized.contains("tropical fizz") -> detectedDrink = "Tropical Fizz"
            normalized.contains("orange citrus") -> detectedDrink = "Orange Citrus"
            normalized.contains("toronja fresh") || normalized.contains("fresh") -> detectedDrink = "Toronja Fresh"
            normalized.contains("tropical zero") -> detectedDrink = "Tropical Zero"
            normalized.contains("citrus natural") || normalized.contains("natural") -> detectedDrink = "Citrus Natural"
        }

        if (detectedDrink != null) {
            if (!isRobotOnline) {
                val offMsg = "MIA está desconectada en este momento. Intenta en unos segundos."
                tvVoiceTitle.text = "⚠️ BARRA DESCONECTADA"
                tvVoiceTitle.setTextColor(ContextCompat.getColor(this, R.color.neon_red))
                tvVoiceHint.text = offMsg
                cardVoiceAssistant.strokeColor = ContextCompat.getColor(this, R.color.neon_red)
                speakMIA(offMsg)
                Snackbar.make(btnEmergencyStop, "⚠️ $offMsg", Snackbar.LENGTH_LONG).show()
                return
            }

            val now = System.currentTimeMillis()
            // Candado de debounce: Mínimo 8 segundos entre órdenes consecutivas
            if (now - lastVoiceOrderTimestamp < 8000L) {
                return
            }
            lastVoiceOrderTimestamp = now

            triggerHapticFeedback()
            cardVoiceAssistant.strokeColor = ContextCompat.getColor(this, R.color.neon_green)

            if (currentMachineBusy) {
                val busyMsg = "El robot dispensador se encuentra ocupado en este momento. Espera a que finalice la copa actual."
                tvVoiceTitle.text = "⚠️ DISPENSADOR OCUPADO"
                tvVoiceTitle.setTextColor(ContextCompat.getColor(this, R.color.neon_amber))
                tvVoiceHint.text = busyMsg
                speakMIA(busyMsg)
            } else {
                val prepMsg = "¡Excelente elección! Marchando tu $detectedDrink al dispensador."
                tvVoiceTitle.text = "🍹 ¡ORDEN DETECTADA!"
                tvVoiceTitle.setTextColor(ContextCompat.getColor(this, R.color.neon_green))
                tvVoiceHint.text = prepMsg
                speakMIA(prepMsg)
                requestCocktail(detectedDrink)
            }
            return
        }

        // 4. Preguntas de Carta / Menú / Qué cócteles tienes
        if (normalized.contains("coctel") || normalized.contains("menu") || normalized.contains("carta") || 
            normalized.contains("trago") || normalized.contains("tienes") || normalized.contains("que hay")) {
            val menuMsg = "Tengo 4 cócteles con vodka: Destornillador, Vodka Toronja Fizz, Tropical Fizz y Orange Citrus; y 3 opciones sin alcohol: Toronja Fresh, Tropical Zero y Citrus Natural."
            tvVoiceTitle.text = "📜 CARTA DE CÓCTELES"
            tvVoiceTitle.setTextColor(ContextCompat.getColor(this, R.color.neon_cyan))
            tvVoiceHint.text = menuMsg
            cardVoiceAssistant.strokeColor = ContextCompat.getColor(this, R.color.neon_cyan)
            speakMIA(menuMsg)
            return
        }

        // 5. Preguntas de Ingredientes y Recetas
        if (normalized.contains("ingrediente") || normalized.contains("lleva") || normalized.contains("receta") || normalized.contains("contiene")) {
            val ingMsg = when {
                normalized.contains("destornillador") || normalized.contains("screwdriver") -> "El Destornillador lleva Vodka y Jugo de naranja."
                normalized.contains("vodka toronja fizz") || normalized.contains("toronja fizz") -> "El Vodka Toronja Fizz lleva Vodka, refresco de toronja Witi y jugo de limón."
                normalized.contains("tropical fizz") -> "El Tropical Fizz lleva Vodka, jugo de naranja y refresco de toronja Witi."
                normalized.contains("orange citrus") -> "El Orange Citrus lleva Vodka, jugo de naranja y jugo de limón."
                normalized.contains("toronja fresh") -> "Toronja Fresh no tiene alcohol; lleva refresco de toronja Witi y jugo de limón."
                normalized.contains("tropical zero") -> "Tropical Zero no tiene alcohol; lleva jugo de naranja y refresco de toronja Witi."
                normalized.contains("citrus natural") -> "Citrus Natural no tiene alcohol; lleva jugo de naranja y jugo de limón."
                else -> "Nuestras bombas tienen Vodka, Jugo de naranja, Jugo de limón y Refresco de toronja Witi. ¿De cuál bebida deseas saber la receta?"
            }
            tvVoiceTitle.text = "🧪 INGREDIENTES"
            tvVoiceTitle.setTextColor(ContextCompat.getColor(this, R.color.neon_green))
            tvVoiceHint.text = ingMsg
            cardVoiceAssistant.strokeColor = ContextCompat.getColor(this, R.color.neon_green)
            speakMIA(ingMsg)
            return
        }

        // 6. Chistes / Humor
        if (normalized.contains("chiste") || normalized.contains("broma") || normalized.contains("gracioso")) {
            val chiste = "¿Por qué los robots nunca nos emborrachamos? ¡Porque nos desconectamos antes del último trago! Jajaja, ¡salud!"
            tvVoiceTitle.text = "😄 CHISTE DE MIA"
            tvVoiceTitle.setTextColor(ContextCompat.getColor(this, R.color.neon_amber))
            tvVoiceHint.text = chiste
            cardVoiceAssistant.strokeColor = ContextCompat.getColor(this, R.color.neon_amber)
            speakMIA(chiste)
            return
        }

        // 7. Identidad / Quién eres
        if (normalized.contains("quien eres") || normalized.contains("como te llamas") || normalized.contains("tu nombre")) {
            val idMsg = "Soy MIA, tu bartender con inteligencia artificial para la Casa Abierta. Cuento con dispensado automatizado en tiempo real por bombas peristálticas y control distribuido."
            tvVoiceTitle.text = "🤖 SOY MIA"
            tvVoiceTitle.setTextColor(ContextCompat.getColor(this, R.color.neon_cyan))
            tvVoiceHint.text = idMsg
            cardVoiceAssistant.strokeColor = ContextCompat.getColor(this, R.color.neon_cyan)
            speakMIA(idMsg)
            return
        }

        // 8. Saludos
        if (normalized.contains("hola") || normalized.contains("buenos") || normalized.contains("buenas") || normalized.contains("hey")) {
            val saludo = "¡Hola! Qué gusto saludarte. Soy MIA, tu bartender robotizada. ¿Qué cóctel te gustaría que te prepare hoy?"
            tvVoiceTitle.text = "👋 ¡HOLA!"
            tvVoiceTitle.setTextColor(ContextCompat.getColor(this, R.color.neon_cyan))
            tvVoiceHint.text = saludo
            cardVoiceAssistant.strokeColor = ContextCompat.getColor(this, R.color.neon_cyan)
            speakMIA(saludo)
            return
        }

        // 9. Se detectó la palabra de activación MIA sin orden concreta
        if (hasWakeWord) {
            val askMsg = "Te escuché decir MÍA. Pídeme un Destornillador, Vodka Toronja Fizz, Tropical Fizz o una opción sin alcohol y con gusto la preparo."
            tvVoiceTitle.text = "MIA: ¿QUÉ DESEAS TOMAR?"
            tvVoiceTitle.setTextColor(ContextCompat.getColor(this, R.color.neon_cyan))
            tvVoiceHint.text = askMsg
            speakMIA(askMsg)
            return
        }

        // Palabras no reconocidas como pedido: volver a estado de reposo sin reiniciar micrófono en bucle
        resetVoiceIdleUi()
    }

    private fun triggerHapticFeedback() {
        try {
            val vibrator = getSystemService(VIBRATOR_SERVICE) as? Vibrator
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                vibrator?.vibrate(VibrationEffect.createOneShot(140, VibrationEffect.DEFAULT_AMPLITUDE))
            } else {
                @Suppress("DEPRECATION")
                vibrator?.vibrate(140)
            }
        } catch (e: Exception) {}
    }

    override fun onResume() {
        super.onResume()
        if (!isListening && !isMiaSpeaking) {
            resetVoiceIdleUi()
        }
    }

    override fun onPause() {
        super.onPause()
        stopListeningInternal()
    }

    override fun onDestroy() {
        super.onDestroy()
        try {
            speechRecognizer?.destroy()
            speechRecognizer = null
        } catch (e: Exception) {}
        try {
            textToSpeech?.stop()
            textToSpeech?.shutdown()
            textToSpeech = null
        } catch (e: Exception) {}
    }

    private fun showEmergencyStopSheet() {
        val pinInput = EditText(this).apply {
            hint = "PIN de operador"
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
            setPadding(48, 32, 48, 24)
        }
        AlertDialog.Builder(this)
            .setTitle("🔒 Acceso Staff")
            .setMessage("Ingresa el PIN de operador para habilitar la parada de emergencia:")
            .setView(pinInput)
            .setNegativeButton("Cancelar", null)
            .setPositiveButton("Verificar") { _, _ ->
                if (pinInput.text?.toString()?.trim() == "1234") {
                    openConfirmedEmergencySheet()
                } else {
                    Snackbar.make(btnEmergencyStop, "🔒 PIN incorrecto (solo operador)", Snackbar.LENGTH_LONG).show()
                }
            }
            .show()
    }

    private fun openConfirmedEmergencySheet() {
        val bottomSheet = BottomSheetDialog(this, R.style.Base_Theme_Bartender)
        val sheetView = LayoutInflater.from(this).inflate(R.layout.dialog_order_sheet, null)
        bottomSheet.setContentView(sheetView)

        val tvEmoji = sheetView.findViewById<TextView>(R.id.sheet_cocktail_emoji)
        val tvName = sheetView.findViewById<TextView>(R.id.sheet_cocktail_name)
        val tvSubtitle = sheetView.findViewById<TextView>(R.id.sheet_cocktail_subtitle)
        val tvBadge = sheetView.findViewById<TextView>(R.id.sheet_cocktail_badge)
        val tvProfile = sheetView.findViewById<TextView>(R.id.sheet_cocktail_profile)
        val tvDetails = sheetView.findViewById<TextView>(R.id.sheet_recipe_details)
        val btnConfirm = sheetView.findViewById<MaterialButton>(R.id.btn_sheet_confirm_order)
        val btnCancel = sheetView.findViewById<TextView>(R.id.btn_sheet_cancel)

        tvEmoji.text = "🛑"
        tvName.text = "Parada de Emergencia"
        tvSubtitle.text = "Corte inmediato de seguridad"
        tvBadge.text = "ALERTA"
        tvBadge.setTextColor(ContextCompat.getColor(this, R.color.neon_red))
        tvProfile.text = "¿Deseas cortar la energía de todas las bombas y motores?"
        tvDetails.text = "Al presionar el botón se enviará la señal inmediata a Firebase para abortar cualquier orden activa en el dispensador de MIA."

        btnConfirm.text = "DETENER TODO INMEDIATAMENTE"
        btnConfirm.backgroundTintList = ContextCompat.getColorStateList(this, R.color.neon_red)

        btnConfirm.setOnClickListener {
            bottomSheet.dismiss()
            firebaseManager.sendEmergencyStop(lifecycleScope) { success ->
                val msg = if (success) "🛑 ¡Parada de emergencia enviada!" else "Fallo al enviar señal"
                Snackbar.make(btnEmergencyStop, msg, Snackbar.LENGTH_LONG).show()
            }
        }

        btnCancel.setOnClickListener {
            bottomSheet.dismiss()
        }

        bottomSheet.show()
    }

    private fun updateCategoryTabStyles() {
        val cyan = ContextCompat.getColor(this, R.color.neon_cyan)
        val green = ContextCompat.getColor(this, R.color.neon_green)
        val dark = ContextCompat.getColor(this, R.color.bg_dark)
        val inactiveBg = ColorStateList.valueOf(0xFF101B2E.toInt())

        if (!showNonAlcoholicOnly) {
            btnTabAlcoholic.backgroundTintList = ColorStateList.valueOf(cyan)
            btnTabAlcoholic.setTextColor(dark)
            btnTabNonAlcoholic.backgroundTintList = inactiveBg
            btnTabNonAlcoholic.setTextColor(green)
        } else {
            btnTabAlcoholic.backgroundTintList = inactiveBg
            btnTabAlcoholic.setTextColor(cyan)
            btnTabNonAlcoholic.backgroundTintList = ColorStateList.valueOf(green)
            btnTabNonAlcoholic.setTextColor(dark)
        }
    }

    private fun populateCocktailsMenu() {
        containerCocktails.removeAllViews()
        orderButtons.clear()
        val inflater = LayoutInflater.from(this)
        val menu = Cocktail.getMenu().filter { it.isAlcoholic == !showNonAlcoholicOnly }

        for (cocktail in menu) {
            val itemView = inflater.inflate(R.layout.item_cocktail, containerCocktails, false)

            val cardRoot = itemView.findViewById<MaterialCardView>(R.id.card_cocktail_root)
            val tvEmoji = itemView.findViewById<TextView>(R.id.tv_cocktail_emoji)
            val tvName = itemView.findViewById<TextView>(R.id.tv_cocktail_name)
            val tvBadge = itemView.findViewById<TextView>(R.id.tv_cocktail_badge)
            val tvProfile = itemView.findViewById<TextView>(R.id.tv_cocktail_profile)
            val tvIngredients = itemView.findViewById<TextView>(R.id.tv_cocktail_ingredients)
            val btnOrder = itemView.findViewById<MaterialButton>(R.id.btn_order_cocktail)
            orderButtons.add(btnOrder)

            tvEmoji.text = cocktail.emoji
            tvName.text = cocktail.name
            tvBadge.text = cocktail.badgeNumber
            tvProfile.text = cocktail.profile
            tvIngredients.text = cocktail.ingredients

            // Al tocar la tarjeta o el botón de pedir, abrir el BottomSheet exclusivo de bar
            val clickListener = View.OnClickListener {
                if (!isRobotOnline) {
                    Snackbar.make(
                        btnEmergencyStop,
                        "⚠️ MIA está desconectada en este momento. Intenta en unos segundos.",
                        Snackbar.LENGTH_LONG
                    ).show()
                    return@OnClickListener
                }
                if (currentMachineBusy) {
                    Snackbar.make(
                        btnEmergencyStop,
                        "⚠️ El dispensador ya está preparando un cóctel. Por favor espera.",
                        Snackbar.LENGTH_LONG
                    ).show()
                    return@OnClickListener
                }
                showCocktailOrderSheet(cocktail)
            }

            cardRoot.setOnClickListener(clickListener)
            btnOrder.setOnClickListener(clickListener)

            containerCocktails.addView(itemView)
        }
        lastRobotState?.let { refreshOrderButtons(it) }
    }

    private fun showCocktailOrderSheet(cocktail: Cocktail) {
        val bottomSheet = BottomSheetDialog(this, R.style.Base_Theme_Bartender)
        val sheetView = LayoutInflater.from(this).inflate(R.layout.dialog_order_sheet, null)
        bottomSheet.setContentView(sheetView)

        val tvEmoji = sheetView.findViewById<TextView>(R.id.sheet_cocktail_emoji)
        val tvName = sheetView.findViewById<TextView>(R.id.sheet_cocktail_name)
        val tvSubtitle = sheetView.findViewById<TextView>(R.id.sheet_cocktail_subtitle)
        val tvBadge = sheetView.findViewById<TextView>(R.id.sheet_cocktail_badge)
        val tvProfile = sheetView.findViewById<TextView>(R.id.sheet_cocktail_profile)
        val tvDetails = sheetView.findViewById<TextView>(R.id.sheet_recipe_details)
        val btnConfirm = sheetView.findViewById<MaterialButton>(R.id.btn_sheet_confirm_order)
        val btnCancel = sheetView.findViewById<TextView>(R.id.btn_sheet_cancel)

        tvEmoji.text = cocktail.emoji
        tvName.text = cocktail.name
        tvSubtitle.text = cocktail.subtitle
        tvBadge.text = cocktail.badgeNumber
        tvProfile.text = cocktail.profile
        tvDetails.text = "${cocktail.recipeDetails}\n\n🧊 Coloca tu vaso con hielo en el punto 0 antes de confirmar."

        btnConfirm.setOnClickListener {
            bottomSheet.dismiss()
            val prepMsg = "¡Excelente elección! Ya estoy preparando tu ${cocktail.name}. ¡Va a quedar sensacional!"
            tvVoiceTitle.text = "🍹 PREPARANDO ${cocktail.name.uppercase()}"
            tvVoiceHint.text = prepMsg
            cardVoiceAssistant.strokeColor = ContextCompat.getColor(this, R.color.neon_green)
            speakMIA(prepMsg)
            requestCocktail(cocktail.name)
        }

        btnCancel.setOnClickListener {
            bottomSheet.dismiss()
        }

        bottomSheet.show()
    }

    private fun showDrinkReadySheet(drinkName: String) {
        val bottomSheet = BottomSheetDialog(this, R.style.Base_Theme_Bartender)
        val sheetView = LayoutInflater.from(this).inflate(R.layout.dialog_drink_ready, null)
        bottomSheet.setContentView(sheetView)

        val tvDrinkName = sheetView.findViewById<TextView>(R.id.dialog_ready_drink_name)
        val btnAccept = sheetView.findViewById<MaterialButton>(R.id.btn_ready_accept)

        tvDrinkName.text = drinkName

        btnAccept.setOnClickListener {
            bottomSheet.dismiss()
        }

        bottomSheet.show()
    }

    private fun requestCocktail(drinkName: String) {
        tvCurrentDrinkTitle.text = "Enviando comanda..."
        tvCurrentActionDetail.text = "Conectando con MIA para preparar tu $drinkName..."
        progressOrder.visibility = View.VISIBLE
        progressOrder.isIndeterminate = true

        firebaseManager.sendOrder(
            drinkName = drinkName,
            scope = lifecycleScope,
            onSuccess = { orderId ->
                Snackbar.make(
                    btnEmergencyStop,
                    "🍹 ¡Comanda enviada! MIA comenzará a preparar tu $drinkName.",
                    Snackbar.LENGTH_LONG
                ).show()
            },
            onError = { err ->
                Snackbar.make(
                    btnEmergencyStop,
                    "❌ Error al enviar orden: $err",
                    Snackbar.LENGTH_LONG
                ).show()
            }
        )
    }

    override fun onStart() {
        super.onStart()
        firebaseManager.startListening(
            scope = lifecycleScope,
            onStateUpdate = { state ->
                updateUiState(state)
            },
            onDrinkCompleted = { drinkName ->
                NotificationHelper.notifyDrinkReady(this, drinkName)
                showDrinkReadySheet(drinkName)
                speakMIA("¡Con mucho gusto! Tu $drinkName ya está servida en el dispensador. ¡Pasa a retirarla y disfrútala!")
            }
        )
    }

    override fun onStop() {
        super.onStop()
        firebaseManager.stopListening()
    }

    private fun updateUiState(state: MIAFirebaseManager.DispenserState) {
        lastRobotState = state
        isRobotOnline = state.isRobotOnline
        currentMachineBusy = state.isBusy

        // 1. Estado del Robot
        if (state.isRobotOnline) {
            tvRobotStatus.text = "En Línea"
            tvRobotStatus.setTextColor(ContextCompat.getColor(this, R.color.neon_green))
            viewStatusDot.setBackgroundResource(R.drawable.shape_dot_online)
        } else {
            tvRobotStatus.text = "Desconectado"
            tvRobotStatus.setTextColor(ContextCompat.getColor(this, R.color.status_offline))
            viewStatusDot.setBackgroundResource(R.drawable.shape_dot_offline)
        }

        // 2. Estado de la Orden
        when {
            state.isBusy -> {
                cardOrderStatus.strokeColor = ContextCompat.getColor(this, R.color.neon_amber)
                tvOrderStepBadge.text = if (state.telemetryTotalSteps > 0) {
                    "PASO ${state.telemetryStep}/${state.telemetryTotalSteps}"
                } else "PREPARANDO"
                tvOrderStepBadge.setTextColor(ContextCompat.getColor(this, R.color.neon_amber))

                val drink = state.currentOrderDrink ?: "Cóctel"
                tvCurrentDrinkTitle.text = "Preparando: $drink"
                tvCurrentActionDetail.text = state.telemetryAction ?: "Dosificando ingredientes..."

                progressOrder.visibility = View.VISIBLE
                if (state.telemetryTotalSteps > 0) {
                    progressOrder.isIndeterminate = false
                    val progressPercent = (state.telemetryStep * 100) / state.telemetryTotalSteps
                    progressOrder.progress = progressPercent
                } else {
                    progressOrder.isIndeterminate = true
                }
            }
            state.currentOrderStatus == "completed" &&
                    state.currentOrderId != null &&
                    state.currentOrderId == firebaseManager.lastRequestedOrderId -> {
                cardOrderStatus.strokeColor = ContextCompat.getColor(this, R.color.neon_green)
                tvOrderStepBadge.text = "¡LISTO!"
                tvOrderStepBadge.setTextColor(ContextCompat.getColor(this, R.color.neon_green))

                val drink = state.currentOrderDrink ?: "Cóctel"
                tvCurrentDrinkTitle.text = "¡$drink Servido! 🥂"
                tvCurrentActionDetail.text = "Tu bebida ya está servida. ¡Pasa a retirarla al dispenser!"
                progressOrder.visibility = View.GONE
            }
            else -> {
                cardOrderStatus.strokeColor = ContextCompat.getColor(this, R.color.card_stroke)
                tvOrderStepBadge.text = "DISPONIBLE"
                tvOrderStepBadge.setTextColor(ContextCompat.getColor(this, R.color.neon_green))

                tvCurrentDrinkTitle.text = "Barra Lista para Servirte"
                tvCurrentActionDetail.text = "Toca cualquier cóctel de la carta para pedirlo."
                progressOrder.visibility = View.GONE
            }
        }

        refreshOrderButtons(state)
    }

    private fun refreshOrderButtons(state: MIAFirebaseManager.DispenserState) {
        // Indicar visualmente en cada botón si el robot está disponible, ocupado u offline
        val btnLabel: String
        val btnAlpha: Float
        val btnBgRes: Int
        val btnTextRes: Int
        when {
            !state.isRobotOnline -> {
                btnLabel = "OFFLINE"
                btnAlpha = 0.45f
                btnBgRes = R.color.status_offline
                btnTextRes = R.color.text_primary
            }
            state.isBusy -> {
                btnLabel = "OCUPADO"
                btnAlpha = 0.55f
                btnBgRes = R.color.status_busy
                btnTextRes = R.color.bg_dark
            }
            else -> {
                btnLabel = "PEDIR"
                btnAlpha = 1.0f
                btnBgRes = R.color.neon_cyan
                btnTextRes = R.color.bg_dark
            }
        }
        val tintList = ColorStateList.valueOf(ContextCompat.getColor(this, btnBgRes))
        val txtColor = ContextCompat.getColor(this, btnTextRes)
        for (btn in orderButtons) {
            btn.text = btnLabel
            btn.alpha = btnAlpha
            btn.backgroundTintList = tintList
            btn.setTextColor(txtColor)
        }
    }

    private fun promptAdminPinForCalibration() {
        val pinInput = EditText(this).apply {
            hint = "PIN Admin"
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
            setPadding(48, 32, 48, 24)
        }
        AlertDialog.Builder(this)
            .setTitle("⚙️ Acceso Admin & Calibración")
            .setMessage("Ingresa el PIN de operador para calibrar carro y bombas:")
            .setView(pinInput)
            .setNegativeButton("Cancelar", null)
            .setPositiveButton("Entrar") { _, _ ->
                if (pinInput.text?.toString()?.trim() == "1234") {
                    Toast.makeText(this, "Cargando calibración actual...", Toast.LENGTH_SHORT).show()
                    firebaseManager.fetchCalibration(lifecycleScope) { cfg ->
                        if (cfg == null) {
                            Snackbar.make(
                                btnEmergencyStop,
                                "⚠️ Calibración no disponible (sin conexión con el robot). Intenta con internet.",
                                Snackbar.LENGTH_LONG
                            ).show()
                        } else {
                            showAdminCalibrationDialog(cfg)
                        }
                    }
                } else {
                    Snackbar.make(btnEmergencyStop, "🔒 PIN incorrecto", Snackbar.LENGTH_LONG).show()
                }
            }
            .show()
    }

    private fun showAdminCalibrationDialog(cfg: MIAFirebaseManager.CalibrationConfig) {
        val scroll = ScrollView(this)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 24, 48, 12)
        }
        scroll.addView(container)

        fun addField(label: String, initialValue: Float): EditText {
            val tv = TextView(this).apply {
                text = label
                textSize = 13f
                setPadding(0, 14, 0, 4)
            }
            val et = EditText(this).apply {
                inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
                setText(initialValue.toString())
            }
            container.addView(tv)
            container.addView(et)
            return et
        }

        val etTramo12 = addField("Tramo 1 → 2 (s) [carro entre bomba 1 y 2]", cfg.tramo12)
        val etTramo23 = addField("Tramo 2 → 3 (s) [carro entre bomba 2 y 3]", cfg.tramo23)
        val etTramo34 = addField("Tramo 3 → 4 (s) [carro entre bomba 3 y 4]", cfg.tramo34)
        val etPump1 = addField("0 → Bomba 1 (s desde origen)", cfg.pump1)
        val etPump2 = addField("0 → Bomba 2 (s desde origen)", cfg.pump2)
        val etPump3 = addField("0 → Bomba 3 (s desde origen)", cfg.pump3)
        val etPump4 = addField("0 → Bomba 4 (s desde origen)", cfg.pump4)
        val etArranque = addField("Arranque por parada (s)", cfg.arranque)
        val etRetroceso = addField("Factor retroceso (0.5 - 1.5)", cfg.retroceso)
        val etPeso = addField("Compensación por peso (+%/100mL, ej. 0.12)", cfg.pesoPor100Ml)
        val etMlSeg = addField("Caudal global bombas (mL/s) [chorro rápido ~40]", cfg.mlPorSeg)
        val etCebado = addField("Cebado extra por paso (s)", cfg.cebado)
        val etOv1 = addField("Salida fija Bomba 1 Toronja (s, 0=auto)", cfg.overridePump1)
        val etOv2 = addField("Salida fija Bomba 2 Limón (s, 0=auto)", cfg.overridePump2)
        val etOv3 = addField("Salida fija Bomba 3 Vodka (s, 0=auto)", cfg.overridePump3)
        val etOv4 = addField("Salida fija Bomba 4 Jugo de naranja (s, 0=auto)", cfg.overridePump4)

        AlertDialog.Builder(this)
            .setTitle("🔧 Calibración Carro y Bombas")
            .setView(scroll)
            .setNegativeButton("Cancelar", null)
            .setNeutralButton("♻️ Predeterminado") { _, _ ->
                val defaults = MIAFirebaseManager.CalibrationConfig()
                firebaseManager.saveCalibration(lifecycleScope, defaults) { ok ->
                    val msg = if (ok) "♻️ Calibración restablecida a predeterminado" else "❌ Error restableciendo"
                    Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
                }
            }
            .setPositiveButton("Guardar en Robot") { _, _ ->
                val v12 = etTramo12.text.toString().toFloatOrNull()
                val v23 = etTramo23.text.toString().toFloatOrNull()
                val v34 = etTramo34.text.toString().toFloatOrNull()
                val vp1 = etPump1.text.toString().toFloatOrNull()
                val vp2 = etPump2.text.toString().toFloatOrNull()
                val vp3 = etPump3.text.toString().toFloatOrNull()
                val vp4 = etPump4.text.toString().toFloatOrNull()
                val varr = etArranque.text.toString().toFloatOrNull()
                val vret = etRetroceso.text.toString().toFloatOrNull()
                val vpeso = etPeso.text.toString().toFloatOrNull()
                val vml = etMlSeg.text.toString().toFloatOrNull()
                val vceb = etCebado.text.toString().toFloatOrNull()
                val ov1 = etOv1.text.toString().toFloatOrNull()
                val ov2 = etOv2.text.toString().toFloatOrNull()
                val ov3 = etOv3.text.toString().toFloatOrNull()
                val ov4 = etOv4.text.toString().toFloatOrNull()

                if (listOf(v12, v23, v34, vp1, vp2, vp3, vp4, varr, vret, vpeso, vml, vceb, ov1, ov2, ov3, ov4).any { it == null }) {
                    Toast.makeText(this, "⚠️ Revisa que todos los campos tengan números válidos", Toast.LENGTH_LONG).show()
                    return@setPositiveButton
                }

                val updated = MIAFirebaseManager.CalibrationConfig(
                    tramo12 = v12!!,
                    tramo23 = v23!!,
                    tramo34 = v34!!,
                    pump1 = vp1!!,
                    pump2 = vp2!!,
                    pump3 = vp3!!,
                    pump4 = vp4!!,
                    arranque = varr!!,
                    retroceso = vret!!,
                    pesoPor100Ml = vpeso!!,
                    mlPorSeg = vml!!,
                    cebado = vceb!!,
                    overridePump1 = ov1!!,
                    overridePump2 = ov2!!,
                    overridePump3 = ov3!!,
                    overridePump4 = ov4!!,
                    revision = cfg.revision
                )
                firebaseManager.saveCalibration(lifecycleScope, updated) { ok ->
                    val msg = if (ok) "✅ Calibración enviada y aplicada al robot" else "❌ Error enviando calibración"
                    Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
                }
            }
            .show()
    }
}
