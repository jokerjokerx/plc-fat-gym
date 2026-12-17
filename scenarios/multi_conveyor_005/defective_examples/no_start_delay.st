(* 缺陷样本：Start 后三条皮带同时启动，缺少 TON(T#40ms) 逐级延时互锁 *)
PROGRAM Main
VAR_INPUT
    Start : BOOL;
    Stop : BOOL;
    JamSensor : BOOL;
    Reset : BOOL;
END_VAR
VAR_OUTPUT
    Belt3 : BOOL;
    Belt2 : BOOL;
    Belt1 : BOOL;
    Alarm : BOOL;
    Running : BOOL;
END_VAR
VAR
    State : INT := 0;
    OldState : INT := 0;
    tStopB2 : TON;
    tStopB3 : TON;
END_VAR
    OldState := State;

    IF JamSensor THEN
        State := 6;
    ELSIF State = 6 THEN
        IF Reset THEN
            State := 0;
        END_IF;
    ELSE
        (* 缺陷：直接由待机跳入全线运行，三条皮带无延时同时启动 *)
        IF (State = 0) AND Start AND NOT Stop THEN
            State := 3;
        END_IF;
        IF Stop AND (State = 3) THEN
            State := 4;
        END_IF;
    END_IF;

    tStopB2(IN := (State = 4), PT := T#30ms);
    tStopB3(IN := (State = 5), PT := T#30ms);

    IF State = 4 THEN
        IF tStopB2.Q THEN State := 5; END_IF;
    ELSIF State = 5 THEN
        IF tStopB3.Q THEN State := 0; END_IF;
    END_IF;

    IF (State = 5) AND (OldState = 4) THEN
        tStopB3(IN := TRUE, PT := T#30ms);
    END_IF;

    Belt3 := (State = 3) OR (State = 4) OR (State = 5);
    Belt2 := (State = 3) OR (State = 4);
    Belt1 := (State = 3);
    Running := (State = 3);
    Alarm := (State = 6);
END_PROGRAM
