package expo.modules.ashnative

import android.Manifest
import android.app.AppOpsManager
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.media.AudioManager
import android.os.Build
import android.os.PowerManager
import android.os.Process
import android.provider.Settings
import android.telephony.SmsManager
import androidx.core.content.ContextCompat
import expo.modules.kotlin.exception.CodedException
import expo.modules.kotlin.exception.Exceptions
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

class SmsPermissionException : CodedException("SEND_SMS permission has not been granted")
class SmsSendException(message: String) : CodedException(message)

/**
 * Native pieces ASH needs that Expo doesn't ship:
 *  - sendSms: send an SMS directly (only after Meji confirmed it in the app).
 *  - getActivity: screen on / in a call / what kind of app is open, for "is Meji free?".
 */
class AshNativeModule : Module() {
  private val context: Context
    get() = appContext.reactContext ?: throw Exceptions.ReactContextLost()

  override fun definition() = ModuleDefinition {
    Name("AshNative")

    AsyncFunction("sendSms") { number: String, body: String ->
      if (ContextCompat.checkSelfPermission(context, Manifest.permission.SEND_SMS) != PackageManager.PERMISSION_GRANTED) {
        throw SmsPermissionException()
      }
      val sms: SmsManager = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        context.getSystemService(SmsManager::class.java)
      } else {
        @Suppress("DEPRECATION")
        SmsManager.getDefault()
      }
      try {
        val parts = sms.divideMessage(body)
        if (parts.size > 1) {
          sms.sendMultipartTextMessage(number, null, parts, null, null)
        } else {
          sms.sendTextMessage(number, null, body, null, null)
        }
      } catch (e: Exception) {
        throw SmsSendException(e.message ?: "SMS failed")
      }
      true
    }

    Function("hasUsageAccess") {
      hasUsageAccess()
    }

    Function("openUsageAccessSettings") {
      val intent = Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
      context.startActivity(intent)
    }

    AsyncFunction("getActivity") {
      val power = context.getSystemService(Context.POWER_SERVICE) as PowerManager
      val audio = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
      val inCall = audio.mode == AudioManager.MODE_IN_CALL || audio.mode == AudioManager.MODE_IN_COMMUNICATION
      val pkg = if (hasUsageAccess()) foregroundPackage() else null
      val category = pkg?.let { categoryOf(it) } ?: "unknown"
      mapOf(
        "screenOn" to power.isInteractive,
        "inCall" to inCall,
        "foregroundPackage" to (pkg ?: ""),
        "category" to category,
        "idle" to (category in IDLE_CATEGORIES),
        "usageAccess" to (pkg != null || hasUsageAccess())
      )
    }
  }

  private fun hasUsageAccess(): Boolean {
    val ops = context.getSystemService(Context.APP_OPS_SERVICE) as AppOpsManager
    val mode = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
      ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), context.packageName)
    } else {
      @Suppress("DEPRECATION")
      ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), context.packageName)
    }
    return mode == AppOpsManager.MODE_ALLOWED
  }

  private fun foregroundPackage(): String? {
    val usm = context.getSystemService(Context.USAGE_STATS_SERVICE) as UsageStatsManager
    val now = System.currentTimeMillis()
    val events = usm.queryEvents(now - 5 * 60 * 1000, now)
    val event = UsageEvents.Event()
    var last: String? = null
    val resumed = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
      UsageEvents.Event.ACTIVITY_RESUMED
    } else {
      @Suppress("DEPRECATION")
      UsageEvents.Event.MOVE_TO_FOREGROUND
    }
    while (events.hasNextEvent()) {
      events.getNextEvent(event)
      if (event.eventType == resumed) last = event.packageName
    }
    return last
  }

  private fun categoryOf(pkg: String): String {
    if (pkg == context.packageName) return "ash"
    if (BROWSERS.any { pkg.startsWith(it) }) return "browser"
    if (IDLE_PACKAGES.any { pkg.startsWith(it) }) return "social"
    if (BUSY_PACKAGES.any { pkg.startsWith(it) }) return "work"
    return try {
      val info: ApplicationInfo = context.packageManager.getApplicationInfo(pkg, 0)
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
        when (info.category) {
          ApplicationInfo.CATEGORY_SOCIAL -> "social"
          ApplicationInfo.CATEGORY_NEWS -> "news"
          ApplicationInfo.CATEGORY_VIDEO -> "video"
          ApplicationInfo.CATEGORY_IMAGE -> "image"
          ApplicationInfo.CATEGORY_AUDIO -> "audio"
          ApplicationInfo.CATEGORY_GAME -> "game"
          ApplicationInfo.CATEGORY_PRODUCTIVITY -> "work"
          ApplicationInfo.CATEGORY_MAPS -> "maps"
          else -> "other"
        }
      } else "other"
    } catch (e: PackageManager.NameNotFoundException) {
      "unknown"
    }
  }

  companion object {
    val IDLE_CATEGORIES = setOf("browser", "social", "news", "video", "image", "audio", "game", "launcher")
    val BROWSERS = listOf("com.android.chrome", "org.mozilla.", "com.opera.", "com.brave.", "com.sec.android.app.sbrowser",
      "com.microsoft.emmx")
    val IDLE_PACKAGES = listOf("com.instagram.", "com.twitter.", "com.zhiliaoapp.musically", "com.ss.android.ugc",
      "com.facebook.katana", "com.reddit.", "com.google.android.youtube", "com.snapchat.", "com.linkedin.")
    val BUSY_PACKAGES = listOf("com.google.android.apps.docs", "com.microsoft.office", "com.slack",
      "com.google.android.gm", "us.zoom.", "com.microsoft.teams", "com.google.android.apps.meetings",
      "com.google.android.apps.maps", "com.waze")
  }
}
