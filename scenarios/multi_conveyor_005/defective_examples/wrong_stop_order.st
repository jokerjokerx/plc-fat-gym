(* 缺陷样本：停机时三条皮带同时全停，未按 Belt1→Belt2→Belt3 顺序延时排空 *)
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
    tStartB2 : TON;
    tStartB1 : TON;
END_VAR
    OldState := State;

    IF JamSensor THEN
        State := 6;
    ELSIF State = 6 THEN
        IF Reset THEN
            State := 0;
        END_IF;
    ELSE
        IF (State = 0) AND Start AND NOT Stop THEN
            State := 1;
        END_IF;
        (* 缺陷：任意活动阶段收到 Stop 立即跳回待机，三条皮带同时停止，无排空延时 *)
        IF Stop AND ((State = 1) OR (State = 2) OR (State = 3)) THEN
            State := 0;
        END_IF;
    END_IF;

    tStartB2(IN := (State = 1), PT := T#40ms);
    tStartB1(IN := (State = 2), PT := T#40ms);

    IF State = 1 THEN
        IF tStartB2.Q THEN State := 2; END_IF;
    ELSIF State = 2 THEN
        IF tStartB1.Q THEN State := 3; END_IF;
    END_IF;

    IF (State = 2) AND (OldState = 1) THEN
        tStartB1(IN := TRUE, PT := T#40ms);
    END_IF;

    Belt3 := (State = 1) OR (State = 2) OR (State = 3);
    Belt2 := (State = 2) OR (State = 3);
    Belt1 := (State = 3);
    Running := (State = 3);
    Alarm := (State = 6);
END_PROGRAM
