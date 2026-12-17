(* 缺陷样本：正向启动 Belt1→Belt2→Belt3（顺序反了，上游先于下游启动导致堆料风险） *)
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
    tStartB3 : TON;
    tStopB2 : TON;
    tStopB3 : TON;
END_VAR
    (*
        缺陷状态机（启动顺序反转为上游→下游）：
          0 待机；1 已启动 Belt1 等待 Belt2；2 Belt1+Belt2 等待 Belt3；3 全线运行；
          4 停机第1级；5 停机第2级；6 堵塞报警锁存
    *)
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

        IF Stop AND ((State = 1) OR (State = 2) OR (State = 3)) THEN
            IF State = 1 THEN
                State := 5;
            ELSE
                State := 4;
            END_IF;
        END_IF;
    END_IF;

    tStartB2(IN := (State = 1), PT := T#40ms);
    tStartB3(IN := (State = 2), PT := T#40ms);
    tStopB2(IN := (State = 4), PT := T#30ms);
    tStopB3(IN := (State = 5), PT := T#30ms);

    IF State = 1 THEN
        IF tStartB2.Q THEN State := 2; END_IF;
    ELSIF State = 2 THEN
        IF tStartB3.Q THEN State := 3; END_IF;
    ELSIF State = 4 THEN
        IF tStopB2.Q THEN State := 5; END_IF;
    ELSIF State = 5 THEN
        IF tStopB3.Q THEN State := 0; END_IF;
    END_IF;

    IF (State = 2) AND (OldState = 1) THEN
        tStartB3(IN := TRUE, PT := T#40ms);
    ELSIF (State = 5) AND (OldState = 4) THEN
        tStopB3(IN := TRUE, PT := T#30ms);
    END_IF;

    (* 缺陷：Belt1 最先启动、Belt3 最后启动 *)
    Belt1 := (State = 1) OR (State = 2) OR (State = 3);
    Belt2 := (State = 2) OR (State = 3) OR (State = 4);
    Belt3 := (State = 3) OR (State = 4) OR (State = 5);
    Running := (State = 3);
    Alarm := (State = 6);
END_PROGRAM
