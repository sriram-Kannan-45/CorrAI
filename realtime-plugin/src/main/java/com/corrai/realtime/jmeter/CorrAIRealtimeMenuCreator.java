package com.corrai.realtime.jmeter;

import java.awt.Window;
import javax.swing.JMenu;
import javax.swing.JMenuItem;
import javax.swing.MenuElement;
import javax.swing.SwingUtilities;
import org.apache.jmeter.gui.GuiPackage;
import org.apache.jmeter.gui.plugin.MenuCreator;

/**
 * Registers {@code Tools -> CorrAI Real-Time Auto-Correlation...} inside Apache JMeter
 * and automatically arms JMeter's {@code HTTP(S) Test Script Recorder} on startup.
 */
public final class CorrAIRealtimeMenuCreator implements MenuCreator {

    private static final String MENU_LABEL = "CorrAI Real-Time Auto-Correlation...";

    public CorrAIRealtimeMenuCreator() {
        RealTimeCorrelationController.getInstance().armOnJMeterStartup();
    }

    @Override
    public JMenuItem[] getMenuItemsAtLocation(MENU_LOCATION location) {
        if (location != MENU_LOCATION.TOOLS) {
            return new JMenuItem[0];
        }
        JMenuItem item = new JMenuItem(MENU_LABEL);
        item.addActionListener(
                e -> {
                    Window owner =
                            GuiPackage.getInstance() != null
                                    ? GuiPackage.getInstance().getMainFrame()
                                    : SwingUtilities.getWindowAncestor(item);
                    CorrAILiveDialog.showSingleton(owner);
                });
        return new JMenuItem[] {item};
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
