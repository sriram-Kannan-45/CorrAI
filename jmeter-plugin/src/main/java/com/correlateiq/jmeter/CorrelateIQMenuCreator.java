package com.correlateiq.jmeter;

import java.awt.event.ActionEvent;
import java.awt.event.ActionListener;
import javax.swing.JMenu;
import javax.swing.JMenuItem;
import javax.swing.MenuElement;
import javax.swing.SwingUtilities;
import org.apache.jmeter.gui.plugin.MenuCreator;

/**
 * Registers "CorrelateIQ Auto-Correlate..." under JMeter's Tools menu.
 */
public class CorrelateIQMenuCreator implements MenuCreator {

    private static final String MENU_LABEL = "CorrelateIQ Auto-Correlate...";
    private final JMenuItem menuItem;

    public CorrelateIQMenuCreator() {
        this.menuItem = new JMenuItem(MENU_LABEL);
        this.menuItem.setName("correlateiq_auto_correlate");
        this.menuItem.addActionListener(new ActionListener() {
            @Override
            public void actionPerformed(ActionEvent e) {
                SwingUtilities.invokeLater(new Runnable() {
                    @Override
                    public void run() {
                        CorrelateIQDialog.showDialog();
                    }
                });
            }
        });
    }

    @Override
    public JMenuItem[] getMenuItemsAtLocation(MENU_LOCATION location) {
        if (location == MENU_LOCATION.TOOLS) {
            return new JMenuItem[] { menuItem };
        }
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
    public void localeChanged() {
        menuItem.setText(MENU_LABEL);
    }
}
