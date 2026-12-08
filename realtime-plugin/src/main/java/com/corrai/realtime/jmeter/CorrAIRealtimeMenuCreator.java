package com.corrai.realtime.jmeter;

import javax.swing.JMenu;
import javax.swing.JMenuItem;
import javax.swing.MenuElement;
import org.apache.jmeter.gui.plugin.MenuCreator;

/**
 * Automatically arms JMeter's {@code HTTP(S) Test Script Recorder} on startup without cluttering
 * JMeter's {@code Tools} menu.
 */
public final class CorrAIRealtimeMenuCreator implements MenuCreator {

    public CorrAIRealtimeMenuCreator() {
        RealTimeCorrelationController.getInstance().armOnJMeterStartup();
    }

    @Override
    public JMenuItem[] getMenuItemsAtLocation(MENU_LOCATION location) {
        return new JMenuItem[0];
    }

    @Override
    public JMenu[] getTopLevelMenus() {
        return new JMenu[0];
    }

    @Override
    public boolean localeChanged(MenuElement menu) {
        return false;
    }

    @Override
    public void localeChanged() {}
}
