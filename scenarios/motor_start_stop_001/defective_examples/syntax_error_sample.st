(* 缺陷样本：急停分支的赋值语句缺少分号，编译阶段报语法错误 *)
PROGRAM Main
VAR_INPUT
    Start : BOOL;
    Stop : BOOL;
    EStop : BOOL;
    Reset : BOOL;
END_VAR
VAR_OUTPUT
    Motor : BOOL;
    Fault : BOOL;
END_VAR
    IF EStop THEN
        Fault := TRUE
        Motor := FALSE;
    END_IF;

    IF Reset AND NOT EStop THEN
        Fault := FALSE;
    END_IF;

    Motor := Start AND NOT Stop AND NOT EStop AND NOT Fault;
END_PROGRAM
