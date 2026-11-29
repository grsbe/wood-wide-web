from woodwideweb.protocol import OutputMsg, SensorMsg, StatusMsg, alive_topic, parse, set_payload, set_topic


def test_sensor_payload_as_printed_by_the_firmware():
    msg = parse(
        "climacontrol/sensors/SCD41_BUS1/state",
        b'{"temperature":20.38,"pressure":null,"humidity":54.17,"co2":796.00,"age":4}',
    )
    assert msg == SensorMsg(
        "climacontrol", "SCD41_BUS1", {"temperature": 20.38, "humidity": 54.17, "co2": 796.0, "pressure": None}, 4.0
    )


def test_sensor_values_outside_physical_limits_are_dropped_individually():
    msg = parse("p/sensors/s/state", b'{"temperature":-500.0,"pressure":925.65,"humidity":130,"co2":null,"age":0}')
    assert msg.values == {"temperature": None, "pressure": 925.65, "humidity": None, "co2": None}


def test_malformed_sensor_payloads_are_rejected():
    for payload in (b"", b"nonsense", b"[1,2]", b'{"temperature":1}', b'{"temperature":1,"age":-1}', b'{"age":"x"}'):
        assert parse("p/sensors/s/state", payload) is None
    assert parse("p/sensors/s/state", b'{"temperature":NaN,"age":1}').values["temperature"] is None


def test_output_state():
    assert parse("climacontrol/outputs/OUT1/state", b"1000") == OutputMsg("climacontrol", "OUT1", 1000)
    assert parse("climacontrol/outputs/OUT 1/state", b" 0\n") == OutputMsg("climacontrol", "OUT 1", 0)
    for payload in (b"1001", b"-1", b"12a", b"", b"1.5", b"99999"):
        assert parse("climacontrol/outputs/OUT1/state", payload) is None


def test_status_and_unrelated_topics():
    assert parse("room2/status", b"online") == StatusMsg("room2", True)
    assert parse("room2/status", b"offline") == StatusMsg("room2", False)
    assert parse("room2/status", b"maybe") is None
    assert parse("room2/outputs/OUT1/set", b"1000") is None
    assert parse("room2/outputs/alive/set", b"1") is None


def test_prefix_and_name_limits_of_the_firmware():
    assert parse("x" * 32 + "/status", b"online") is None
    assert parse("p/outputs/" + "n" * 25 + "/state", b"0") is None
    assert parse("farm/room2/outputs/OUT1/state", b"7") == OutputMsg("farm/room2", "OUT1", 7)


def test_command_topics_and_payload_are_plain_digits():
    assert set_topic("climacontrol", "OUT1") == "climacontrol/outputs/OUT1/set"
    assert alive_topic("climacontrol") == "climacontrol/outputs/alive/set"
    assert [set_payload(v) for v in (0, 1000, 1500, -3, 499.6)] == ["0", "1000", "1000", "0", "499"]
