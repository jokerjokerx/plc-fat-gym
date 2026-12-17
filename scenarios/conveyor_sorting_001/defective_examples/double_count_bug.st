(* 缺陷样本：未使用边沿检测，按 PartSensor 电平在每个扫描周期重复计数并反复触发推杆 *)
PROGRAM Main
VAR_INPUT
    Start : BOOL;
    Stop : BOOL;
    PartSensor : BOOL;
    MetalSensor : BOOL;
    SensorFault : BOOL;
    FaultReset : BOOL;
END_VAR
VAR_OUTPUT
    Conveyor : BOOL;
    DiverterA : BOOL;
    DiverterB : BOOL;
    CountA : INT;
    CountB : INT;
    TotalCount : INT;
    FaultAlarm : BOOL;
END_VAR
VAR
    Run : BOOL;
    divPulse : TON;
    NewPart : BOOL;
    PulseOn : BOOL;
END_VAR
    IF SensorFault THEN
        Run := FALSE;
        FaultAlarm := TRUE;
        DiverterA := FALSE;
        DiverterB := FALSE;
    ELSIF FaultReset THEN
        FaultAlarm := FALSE;
    END_IF;

    IF Stop THEN
        Run := FALSE;
        DiverterA := FALSE;
        DiverterB := FALSE;
    ELSIF Start AND NOT Stop AND NOT FaultAlarm AND NOT SensorFault THEN
        Run := TRUE;
    END_IF;

    (* 缺陷：没有 R_TRIG，PartSensor 持续 TRUE 时每个扫描周期都加一 *)
    NewPart := FALSE;
    IF Run AND NOT SensorFault AND NOT FaultAlarm AND PartSensor THEN
        NewPart := TRUE;
        IF MetalSensor THEN
            DiverterA := TRUE;
            DiverterB := FALSE;
            CountA := CountA + 1;
        ELSE
            DiverterB := TRUE;
            DiverterA := FALSE;
            CountB := CountB + 1;
        END_IF;
    END_IF;

    IF NewPart THEN
        divPulse(IN := FALSE, PT := T#40ms);
    END_IF;
    PulseOn := DiverterA OR DiverterB;
    divPulse(IN := PulseOn, PT := T#40ms);
    IF divPulse.Q THEN
        DiverterA := FALSE;
        DiverterB := FALSE;
    END_IF;

    Conveyor := Run;
    TotalCount := CountA + CountB;
END_PROGRAM
