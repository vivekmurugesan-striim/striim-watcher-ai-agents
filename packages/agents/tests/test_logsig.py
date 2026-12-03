"""Log signatures, using message shapes taken from a real StriimWatcher
``striim_mon_log_watcher`` table."""

from __future__ import annotations

from sw_agents.logsig import entity_for, signature, title_for


def test_thread_names_do_not_split_a_java_error():
    a = signature("ERROR", "RMIWebSocket-4 com.webaction.web.api.MonitoringAPI.getStats (MonitoringAPI.java:812)")
    b = signature("ERROR", "RMIWebSocket-0 com.webaction.web.api.MonitoringAPI.getStats (MonitoringAPI.java:812)")
    c = signature(
        "ERROR",
        "hz.musing_kowalevski.event-3 com.hazelcast.logging.impl.LoggingServiceImpl$DefaultLogger.log "
        "(LoggingServiceImpl.java:42)",
    )
    d = signature(
        "ERROR",
        "hz.loving_raman.event-1 com.hazelcast.logging.impl.LoggingServiceImpl$DefaultLogger.log "
        "(LoggingServiceImpl.java:42)",
    )
    assert a.key == b.key and a.label == "MonitoringAPI.getStats"
    assert c.key == d.key and c.label == "LoggingServiceImpl$DefaultLogger.log"
    assert a.key != c.key


def test_smart_alert_numbers_are_masked():
    a = signature("OJet_MemoryUsageApply:target", "OJet Apply Session Memory Usage 99.62 (>90) %")
    b = signature("OJet_MemoryUsageApply:target", "OJet Apply Session Memory Usage 91.605 (>90) %")
    assert a.key == b.key and a.is_smart_alert and a.family == "OJet_MemoryUsageApply"
    assert a.component is None  # "target" names nothing useful

    halted = signature("Application_Halted:admin.Orders", "Application admin.Orders halted")
    assert halted.component == "admin.Orders"


def test_ids_and_addresses_are_masked():
    a = signature("WARN", "Lost connection to 10.0.0.12:5432 for txn 01f1a4a3-68d6-fb21-83fa-b64e4a560153")
    b = signature("WARN", "Lost connection to 10.0.0.99:5432 for txn 01f1a54f-b326-57f1-a994-b64e4a560153")
    assert a.key == b.key


def test_entities_and_titles():
    err = signature("ERROR", "RMIWebSocket-4 com.webaction.web.api.MonitoringAPI.getStats (X.java:1)")
    assert entity_for(err, "N/A", "S172_31_1_16") == ("node", "S172_31_1_16")
    assert entity_for(err, "admin.Orders", "S172") == ("application", "admin.Orders")
    assert title_for(err, "S172_31_1_16") == "S172_31_1_16: MonitoringAPI.getStats errors"

    halted = signature("Application_Halted:admin.Orders", "halted")
    assert entity_for(halted, "", "S1") == ("application", "admin.Orders")
    idle = signature("Source_Idle:admin.OrdersSource", "No new event received in last 606.7 (>600) seconds.")
    assert entity_for(idle, None, "S1") == ("component", "admin.OrdersSource")
    assert title_for(idle, "admin.OrdersSource") == "admin.OrdersSource: Source_Idle alerts"
