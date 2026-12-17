package com.ttamng97.snaptranslate.service

import android.content.Intent
import android.os.Build
import android.provider.Settings
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import com.ttamng97.snaptranslate.ui.MainActivity
import com.ttamng97.snaptranslate.ui.ProjectionPermissionActivity

/**
 * Android Quick Settings tile to toggle the floating translation bubble in 1 tap.
 */
class SnapTranslateTileService : TileService() {

    override fun onStartListening() {
        super.onStartListening()
        syncTileState()
    }

    override fun onClick() {
        super.onClick()
        if (FloatingTranslateService.isRunning) {
            startService(
                Intent(this, FloatingTranslateService::class.java).apply {
                    action = FloatingTranslateService.ACTION_STOP
                }
            )
            syncTileState()
            return
        }

        val target = if (Settings.canDrawOverlays(this)) {
            Intent(this, ProjectionPermissionActivity::class.java)
        } else {
            Intent(this, MainActivity::class.java)
        }.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            val pi = android.app.PendingIntent.getActivity(
                this,
                0,
                target,
                android.app.PendingIntent.FLAG_IMMUTABLE
            )
            startActivityAndCollapse(pi)
        } else {
            @Suppress("DEPRECATION")
            startActivityAndCollapse(target)
        }
    }

    private fun syncTileState() {
        qsTile?.let { tile ->
            tile.state = if (FloatingTranslateService.isRunning) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE
            tile.updateTile()
        }
    }
}
